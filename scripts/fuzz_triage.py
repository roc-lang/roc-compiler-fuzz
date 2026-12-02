#!/usr/bin/env python3
"""Triage a fuzz run's crashes and optionally file them on roc-lang/roc.

Two subcommands, both run by .github/workflows/fuzz.yml:

triage
    Replays every minimized crash through the target's repro executable
    (`zig build build-repro-<target>` in roc), groups the crashes by a stable
    signature (the normalized panic message plus the top compiler stack
    frames), and writes one directory per group plus a Markdown summary.
    A run is *saturated* when its smallest reproducing crash is at most
    --saturation-bytes long: when a program that short crashes, most longer
    programs crash the same way, so the run explores little.

file-issues
    Files the triaged groups as issues, smallest reproducer first, with the
    repro command, the stack, and (for generator targets) the generated
    source. Conservative by construction: at most --max-issues per call, and
    a group is skipped when an issue carrying its signature is open or was
    closed as not planned or as a duplicate. One closed as completed is
    filed again and linked as a possible regression. Needs `gh` authenticated (GH_TOKEN) for the target
    repository.

Standard library only; `gh` must be on PATH for file-issues.
"""

import argparse
import base64
import hashlib
import os
import re
import subprocess
import sys

# Targets whose input bytes drive a program generator rather than being Roc
# source. Their issues include the generated program from `repro -v`.
GENERATOR_TARGETS = {"format", "typecheck", "build", "build-errors", "check-syntax"}

FRAME_RE = re.compile(r"^(?P<path>\S+?):\d+:\d+: 0x[0-9a-fA-F]+ in (?P<fn>\S+)")
PANIC_RE = re.compile(r"panic: (?P<msg>.*)$")
KNOWN_FAULTS = (
    "The Roc compiler overflowed its stack memory.",
    "Segmentation fault in the Roc compiler",
    "The Roc compiler divided by zero.",
)
STACK_FRAMES = 4
MAX_REPORTED_OUTPUT_LINES = 120


def normalize_message(msg):
    msg = re.sub(r"0x[0-9a-fA-F]+", "0x?", msg)
    msg = re.sub(r"\d+", "N", msg)
    return msg.strip()


def normalize_fn(fn):
    fn = re.sub(r"__anon_\d+", "", fn)
    fn = re.sub(r"__\d+$", "", fn)
    return fn


def relative_source_path(path):
    for marker in ("/src/", "/test/"):
        idx = path.rfind(marker)
        if idx != -1:
            return path[idx + 1 :]
    return os.path.basename(path)


def is_runtime_frame(path, fn):
    if "/lib/std/" in path or "/lib/compiler_rt" in path or "/lib/ubsan_rt" in path:
        return True
    return fn.startswith(("debug.", "builtin.", "posix.", "start.", "Thread."))


def signature_of(output, returncode):
    """Returns (message, frames) for a crash's combined stdout/stderr."""
    message = None
    for line in output.splitlines():
        m = PANIC_RE.search(line)
        if m:
            message = normalize_message(m.group("msg"))
            break
        for fault in KNOWN_FAULTS:
            if fault in line:
                message = fault
                break
        if message:
            break
        if "leaked" in line and "error(gpa)" in line:
            message = "memory leak"
            break
    if message is None:
        if returncode < 0:
            message = f"killed by signal {-returncode}"
        else:
            message = f"exit status {returncode}"

    frames = []
    for line in output.splitlines():
        m = FRAME_RE.match(line.strip())
        if not m:
            continue
        path, fn = m.group("path"), normalize_fn(m.group("fn"))
        if is_runtime_frame(path, fn):
            continue
        frames.append(f"{relative_source_path(path)}:{fn}")
        if len(frames) == STACK_FRAMES:
            break
    return message, frames


def run_repro(repro, args, timeout):
    try:
        proc = subprocess.run(
            [repro, *args],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        out = exc.stdout or b""
        return None, out.decode("utf-8", "replace")
    return proc.returncode, proc.stdout.decode("utf-8", "replace")


def truncate_lines(text, limit):
    lines = text.splitlines()
    if len(lines) <= limit:
        return text
    return "\n".join(lines[:limit] + [f"... ({len(lines) - limit} more lines)"])


def cmd_triage(args):
    os.makedirs(args.out, exist_ok=True)
    names = sorted(
        n for n in os.listdir(args.crashes) if os.path.isfile(os.path.join(args.crashes, n)) and n.startswith("id:")
    )
    names = names[: args.max]

    groups = {}  # hash -> dict
    not_reproduced = []
    for name in names:
        path = os.path.join(args.crashes, name)
        with open(path, "rb") as f:
            data = f.read()
        code, output = run_repro(args.repro, [path], args.timeout)
        if code is None:
            not_reproduced.append((name, len(data), "timed out"))
            continue
        if code == 0:
            not_reproduced.append((name, len(data), "exited 0"))
            continue
        message, frames = signature_of(output, code)
        signature = message + "\n" + "\n".join(frames)
        sig_hash = hashlib.sha256(signature.encode()).hexdigest()[:16]
        group = groups.get(sig_hash)
        if group is None:
            group = groups[sig_hash] = {
                "hash": sig_hash,
                "message": message,
                "frames": frames,
                "signature": signature,
                "count": 0,
                "smallest": None,
            }
        group["count"] += 1
        if group["smallest"] is None or len(data) < len(group["smallest"][1]):
            group["smallest"] = (name, data, output)

    ordered = sorted(groups.values(), key=lambda g: (len(g["smallest"][1]), -g["count"], g["hash"]))
    for group in ordered:
        gdir = os.path.join(args.out, "groups", group["hash"])
        os.makedirs(gdir, exist_ok=True)
        name, data, output = group["smallest"]
        with open(os.path.join(gdir, "input"), "wb") as f:
            f.write(data)
        with open(os.path.join(gdir, "base64"), "w") as f:
            f.write(base64.b64encode(data).decode())
        with open(os.path.join(gdir, "signature"), "w") as f:
            f.write(group["signature"] + "\n")
        with open(os.path.join(gdir, "output"), "w") as f:
            f.write(truncate_lines(output, MAX_REPORTED_OUTPUT_LINES) + "\n")
        with open(os.path.join(gdir, "count"), "w") as f:
            f.write(f"{group['count']}\n")
        if args.target in GENERATOR_TARGETS:
            _, verbose = run_repro(args.repro, ["-v", os.path.join(gdir, "input")], args.timeout)
            with open(os.path.join(gdir, "verbose"), "w") as f:
                f.write(truncate_lines(verbose, MAX_REPORTED_OUTPUT_LINES) + "\n")

    reproduced_sizes = [len(g["smallest"][1]) for g in ordered]
    smallest = min(reproduced_sizes) if reproduced_sizes else None
    saturated = smallest is not None and smallest <= args.saturation_bytes

    with open(os.path.join(args.out, "groups.tsv"), "w") as f:
        f.write("hash\tcount\tsmallest_bytes\tmessage\ttop_frame\n")
        for g in ordered:
            top = g["frames"][0] if g["frames"] else ""
            f.write(f"{g['hash']}\t{g['count']}\t{len(g['smallest'][1])}\t{g['message']}\t{top}\n")
    with open(os.path.join(args.out, "distinct_crashes"), "w") as f:
        f.write(f"{len(ordered)}\n")
    with open(os.path.join(args.out, "saturated"), "w") as f:
        f.write("true\n" if saturated else "false\n")

    lines = [f"## Crash triage: `{args.target}`", ""]
    lines.append(
        f"{len(names)} minimized crashes replayed: {len(ordered)} distinct signatures, "
        f"{len(not_reproduced)} did not reproduce outside AFL++."
    )
    if saturated:
        lines += [
            "",
            f"> [!WARNING]",
            f"> **Saturated:** the smallest reproducing crash is {smallest} bytes "
            f"(threshold {args.saturation_bytes}). Most inputs likely crash the same way, "
            f"so this run explored little. Fix this crash first.",
        ]
    if ordered:
        lines += ["", "| Signature | Crashes | Smallest | Message | Top frame |", "|---|---|---|---|---|"]
        for g in ordered:
            top = g["frames"][0] if g["frames"] else ""
            msg = g["message"].replace("|", "\\|")
            lines.append(f"| `{g['hash']}` | {g['count']} | {len(g['smallest'][1])} B | {msg} | `{top}` |")
    summary = "\n".join(lines) + "\n"
    with open(os.path.join(args.out, "summary.md"), "w") as f:
        f.write(summary)
    print(summary)
    step_summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if step_summary:
        with open(step_summary, "a") as f:
            f.write(summary)
    github_output = os.environ.get("GITHUB_OUTPUT")
    if github_output:
        with open(github_output, "a") as f:
            f.write(f"saturated={'true' if saturated else 'false'}\n")
            f.write(f"distinct={len(ordered)}\n")
            f.write(f"smallest={'' if smallest is None else smallest}\n")
    return 0


def gh(*args, check=True):
    proc = subprocess.run(["gh", *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if check and proc.returncode != 0:
        sys.stderr.write(proc.stderr)
        raise SystemExit(f"gh {' '.join(args[:2])} failed with status {proc.returncode}")
    return proc.stdout


def existing_issues(repo, sig_hash):
    """Issues in `repo` whose body carries this signature: (number, state, state_reason)."""
    out = gh(
        "issue", "list", "--repo", repo, "--state", "all", "--limit", "20",
        "--search", f"{sig_hash} in:body",
        "--json", "number,state,stateReason",
        "--template", "{{range .}}{{.number}}\t{{.state}}\t{{.stateReason}}\n{{end}}",
    )
    found = []
    for line in out.splitlines():
        parts = line.split("\t")
        if len(parts) == 3:
            found.append((int(parts[0]), parts[1], parts[2]))
    return found


def read(path, default=""):
    try:
        with open(path) as f:
            return f.read()
    except FileNotFoundError:
        return default


def cmd_file_issues(args):
    groups_dir = os.path.join(args.triage, "groups")
    tsv = read(os.path.join(args.triage, "groups.tsv")).splitlines()[1:]
    filed = 0
    saturated = read(os.path.join(args.triage, "saturated")).strip() == "true"
    for row in tsv:
        if filed >= args.max_issues:
            print(f"Reached the cap of {args.max_issues} issues for this run; not filing the rest.")
            break
        sig_hash, count, size, message, top = row.split("\t")
        existing = existing_issues(args.repo, sig_hash)
        blocking = [n for n, state, reason in existing if state == "OPEN" or reason in ("NOT_PLANNED", "DUPLICATE")]
        if blocking:
            print(f"{sig_hash}: already tracked by #{blocking[0]}, skipping.")
            continue
        fixed_before = [n for n, state, _ in existing if state == "CLOSED"]

        gdir = os.path.join(groups_dir, sig_hash)
        b64 = read(os.path.join(gdir, "base64")).strip()
        output = read(os.path.join(gdir, "output"))
        verbose = read(os.path.join(gdir, "verbose"))
        where = f" in `{top.split(':')[-1]}`" if top else ""
        title = f"Fuzzer crash ({args.target}): {message}{where}"
        if len(title) > 120:
            title = title[:117] + "..."

        body = [
            f"The scheduled [roc-compiler-fuzz]({args.run_url}) run found this crash in `fuzz-{args.target}` "
            f"at roc commit {args.commit}. {count} minimized crashes in that run share its signature; "
            f"this is the smallest ({size} bytes).",
            "",
            "```",
            f"zig build run-repro-{args.target} -- -b {b64} -v",
            "```",
        ]
        if args.target not in GENERATOR_TARGETS:
            try:
                source = base64.b64decode(b64).decode("utf-8")
                body += ["", "Input:", "", "````roc", source, "````"]
            except UnicodeDecodeError:
                pass
        else:
            body += [
                "",
                "<details><summary>Generated program (<code>repro -v</code> output)</summary>",
                "",
                "````",
                verbose.rstrip(),
                "````",
                "",
                "</details>",
            ]
        body += [
            "",
            "<details><summary>Crash output</summary>",
            "",
            "````",
            output.rstrip(),
            "````",
            "",
            "</details>",
            "",
        ]
        if saturated:
            body.append("This run was saturated: its smallest crash is only a few bytes long, so fixing this one first lets the fuzzer reach further.")
            body.append("")
        if fixed_before:
            body.append(f"Possibly a regression: closed issue #{fixed_before[0]} had the same signature.")
            body.append("")
        body.append(f"Fuzz signature: `{sig_hash}` (filed automatically; the fuzzer skips signatures with an open issue)")

        if args.dry_run:
            print(f"--- would file on {args.repo}: {title}\n" + "\n".join(body))
        else:
            url = gh("issue", "create", "--repo", args.repo, "--title", title, "--body", "\n".join(body)).strip()
            print(f"{sig_hash}: filed {url}")
        filed += 1
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    t = sub.add_parser("triage")
    t.add_argument("--target", required=True)
    t.add_argument("--repro", required=True, help="path to the target's repro executable")
    t.add_argument("--crashes", required=True, help="directory of minimized crashes (AFL++ id:* files)")
    t.add_argument("--out", required=True)
    t.add_argument("--max", type=int, default=200, help="replay at most this many crashes")
    t.add_argument("--timeout", type=int, default=30, help="seconds per replay")
    t.add_argument("--saturation-bytes", type=int, default=8)

    f = sub.add_parser("file-issues")
    f.add_argument("--target", required=True)
    f.add_argument("--triage", required=True, help="the --out directory of a triage run")
    f.add_argument("--repo", required=True)
    f.add_argument("--commit", required=True)
    f.add_argument("--run-url", required=True)
    f.add_argument("--max-issues", type=int, default=1)
    f.add_argument("--dry-run", action="store_true")

    args = parser.parse_args()
    if args.command == "triage":
        return cmd_triage(args)
    return cmd_file_issues(args)


if __name__ == "__main__":
    sys.exit(main())
