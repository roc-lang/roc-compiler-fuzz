# Fuzz the Roc compiler on Linux

A fuzzer tries many small inputs and saves the ones that make the compiler
crash or hang. Start with `parse` to exercise how Roc reads source files.
The archive includes AFL++, the instrumented compiler stages, and seed inputs.
You only need Zig for the optional source-level replay below.

## Start your first run

1. Use an x86_64 Linux machine (`uname -m` should print `x86_64`).
   Ubuntu 24.04 is the CI environment. The fuzzers are statically linked with
   musl. The AFL++ executables need a host with compatible glibc.
2. Download the `.tar.zst` asset from the [latest fuzzers release](https://github.com/roc-lang/roc-compiler-fuzz/releases/tag/latest).
   In the download directory, extract it with GNU tar and zstd:

   ```sh
   tar xf roc-fuzzers-*-x86_64-linux-musl.tar.zst
   cd roc-fuzzers
   ```

3. On a dedicated fuzzing machine, run `sudo bin/afl-system-config` to tune
   Linux for AFL++. This changes system-wide settings, including crash handling
   and address randomization.
   If you lack admin access, follow the setup guidance printed by AFL++.
4. Start with `./run.sh parse`. AFL++ shows execution counts and saved crashes
   and hangs. Let it run as long as you like. Press Ctrl-C to stop, and repeat
   the same command to resume the saved queue.

Use `./run.sh --help` to list the available lanes. Each has its own output
directory. For example, `./run.sh parse-debug` checks additional assumptions
inside the compiler and writes to `out-parse-debug/`.
Use the default lane for throughput and Debug when you want those extra checks.

| Targets | What they exercise | Starting input |
| --- | --- | --- |
| tokenize, parse, canonicalize | Read Roc source and resolve its names | Roc files in `corpus/<target>/`, with `roc.dict` for keywords |
| format, typecheck, build, build-errors | Generate Roc programs to check formatting, types, compilation, or handling of type errors | One byte in `seed/` that the generator turns into a program |

## Report a compiler bug

1. Look for files named `id:*` in `out-<lane>/default/crashes/` or
   `out-<lane>/default/hangs/`. Keep the original input and note which
   directory it came from. Files in `queue/` are normal fuzzing progress.
2. For a crash, try to make a smaller input from the bundle directory.
   Set `input` to the actual saved file and `lane` to the target you ran:

   ```sh
   lane=parse
   input='out-parse/default/crashes/REPLACE_WITH_FILENAME'
   AFL_MAP_SIZE=131072 bin/afl-tmin -i "$input" -o minimized.bin -m 3500 -- "bin/fuzz-$lane"
   ```

   If minimization fails, attach the original. For a hang, attach the saved
   input and include the timeout from `run.sh`.
3. For generator targets the bytes are instructions to a generator whose
   behavior changes over time. If you have Zig, capture the generated Roc
   program and diagnostic output from the matching compiler checkout. From
   the extracted bundle, using the lane and input variables above:

   ```sh
   bundle=$PWD
   git clone https://github.com/roc-lang/roc.git roc-src
   cd roc-src
   git checkout --detach "$(cat "$bundle/ROC_COMMIT")"
   # Use the minimum_zig_version specified in build.zig.zon.
   zig build "run-repro-$lane" -- -v "$bundle/$input" > "$bundle/replay.txt" 2>&1
   ```

4. Search for an existing report, then open a [Roc compiler issue](https://github.com/roc-lang/roc/issues).
   Give it a descriptive title such as “parse-debug crashes while reading a record”.
   Include the full SHA from `ROC_COMMIT`, the exact `./run.sh` command, Linux
   distribution, and whether you saw a crash or hang.
   Describe what you observed. Attach the input as a file (zip binary inputs),
   any minimized input, and the generated program or
   replay output if available. An input and its matching SHA are useful even
   if you couldn't minimize it or build Roc locally.
