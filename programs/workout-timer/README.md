# Workout timer

A command-line version of the 15-Minute Workout Timer: a 4-week plan with five workouts a week, a timed session for each workout day, and a tracker for ticking days off. It is written in Truss as a learning example, so the code is small and the interesting facts about it are proved by the compiler.

The plan starts on Monday, November 30, 2026. Days are numbered 1 to 28.

## Set up from scratch

You need an Apple Silicon Mac or a 64-bit Linux machine (ARM or x86-64). Intel Macs and Windows are not supported by Truss; on Windows, use WSL.

1. Install the build tools. On a Mac, run `xcode-select --install`. On Linux, install `git` and a C compiler (`sudo apt install git build-essential` on Ubuntu).
2. Install the current stable Rust from [rustup.rs](https://rustup.rs), then open a new terminal. This app was built with Rust 1.97.
3. Download this branch:

   ```sh
   git clone --depth 1 -b workout-timer https://github.com/swathi9488/truss.git
   cd truss
   ```

4. Build the Truss toolchain. This takes a few minutes and needs no network:

   ```sh
   sh tools/install-truss.sh "$HOME/truss-toolchain"
   export PATH="$HOME/truss-toolchain/bin:$PATH"
   truss --version
   ```

   The installer refuses to overwrite an existing directory, so pick a new name if you run it again. The `export` line lasts for the current terminal. Add it to `~/.zshrc` or `~/.bashrc` to keep it.

## Run it

Run these from the repository root. [Chapter 1](../../docs/language/01-getting-started.md) of the language manual has more on the toolchain.

```sh
truss run programs/workout-timer                 # the 4-week tracker
truss run programs/workout-timer -- day 5        # day 5: its workout and the full session
truss run programs/workout-timer -- run 5        # run day 5's session in real time, then tick it off
truss run programs/workout-timer -- tick 4       # tick day 4 off
truss run programs/workout-timer -- untick 4     # undo that
```

Ticks are saved in `workout-ticks.txt` in the directory you run from.

`truss check programs/workout-timer` checks the proofs without building.

## Where to start reading

Read in this order. Each step adds one Truss idea.

| Step | File | What it shows |
| --- | --- | --- |
| 1 | [`packages/fitness/workout-plan/1.0.0/workout_plan.truss`](packages/fitness/workout-plan/1.0.0/workout_plan.truss) | The **contract**: three function signatures and what each one promises. No code. |
| 2 | [`packages/fitness/four-week-plan/1.0.0/four_week.truss`](packages/fitness/four-week-plan/1.0.0/four_week.truss) | The **provider**: the code that keeps those promises, with loop invariants. |
| 3 | [`packages/fitness/four-week-plan/1.0.0/package.proof`](packages/fitness/four-week-plan/1.0.0/package.proof) | The **proof** the compiler saved for the provider. |
| 4 | [`package.truss`](package.truss) | The **manifest**: which contracts the app uses and which provider implements each. |
| 5 | [`main.truss`](main.truss) | The entry point. `parse_day` turns a command-line word into a day and promises the day is in range. |
| 6 | [`show.truss`](show.truss) | The two screens. `say_session` prints a session and promises it ends at 15:00. |
| 7 | [`ticks.truss`](ticks.truss), [`timer.truss`](timer.truss), [`text.truss`](text.truss), [`words.truss`](words.truss) | Saving ticks, real-time waiting, output helpers and the exercise names. Plain code without proof clauses. |

## What the compiler proves

These hold for every possible input, not only the ones a test tries.

- **Every session is exactly 15 minutes.** `session_seconds` promises `result == 900` for all four weeks. The provider adds up a 2-minute warm-up, twelve work-and-rest intervals and a 1-minute cool-down, and each loop carries an invariant that says what the total is so far.
- **Work plus rest is always one minute.** `interval` promises `work + rest == 60`, which is what lets the line above hold even though the split changes from 40/20 to 50/10 over the four weeks.
- **The printed session ends at 15:00.** `say_session` in `show.truss` advances its own clock as it prints each row and promises the clock reads 900 at the end. The times you see on screen come from that clock.
- **A day number is always in range.** `parse_day` promises any day it returns is below 28. `show_day` and `set_tick` require `day < 28`, so `main` can only call them with a day that came through `parse_day`.
- **The proved functions cannot crash.** The contract's functions, `parse_day` and `week_of` are marked `terminates`, which makes the compiler prove they finish without an overflow or an out-of-range read.

## Break it and watch the compiler object

Work in a scratch copy so the checked-in files stay as they are. The copy drops the published proofs, which makes the compiler check the provider's code directly and point at the failing line.

```sh
scratch=$(mktemp -d)
cp -R programs/workout-timer "$scratch/app"
cd "$scratch/app"
rm packages/fitness/*/1.0.0/package.proof packages/fitness/*/1.0.0/package.lock
printf 'package "fitness/four-week-plan" {}\n' > packages/fitness/four-week-plan/1.0.0/package.truss
truss lock .
truss check .
```

Make one change, check, then undo it. After a change inside `packages/`, run `truss lock .` before `truss check .`, because the lock pins those files.

| Change | The compiler says |
| --- | --- |
| In `four_week.truss`, give week 4 a 15-second rest: `Interval { work: 50, rest: 15 }` | `postcondition is not established on every return` at `work + rest == 60` |
| In `four_week.truss`, make the cool-down loop add 25 | `loop invariant is not preserved` |
| In `main.truss`, let `parse_day` accept 29: `number > 29` | `postcondition is not established on every return` at `Some(day) => day < 28` |
| In `main.truss`, call `show_day(40, false)` | `call precondition is not established`, pointing at `requires day < 28` |
| In `show.truss`, delete `clock = clock + pace.rest` | `loop invariant is not preserved` in `say_session` |

## What is not proved

- `text.truss`, `words.truss`, `ticks.truss` and `timer.truss` have no proof clauses. Their array reads and arithmetic are checked when the program runs and would stop it with a trap if they went wrong.
- Nothing proves the plan is a good workout. The compiler proves the code matches the contract, and the contract is only as right as what it says.
- The compiler trusts the operating system to read the clock and write the file as asked.

## How it differs from the original app

- It runs in a terminal. There are no buttons, colors or sounds, apart from the terminal bell at the end of each step in `run`.
- `run` waits by reading the clock in a loop, because the Truss library has a clock but no sleep. It keeps one processor core busy for the 15 minutes.
- It does not know today's date. You name the day by number, and any day can be ticked.
- Ticks are saved in a local file, not in an account.

## The published proofs

The contract and the provider each ship a `package.lock` and a `package.proof`, and the app's lock pins both. To regenerate them after changing the provider, follow [Publish and check a package proof](../../docs/language/13-reusing-proofs.md#publish-and-check-a-package-proof): stage the provider with only the contract in its local `packages` store, then run `truss lock --target aarch64-apple-darwin`, `truss proof update`, and copy the two files back. Then re-run `truss lock programs/workout-timer` for each target.

The app has locks for `aarch64-apple-darwin` (`package.lock`), `x86_64-unknown-linux-gnu` and `aarch64-unknown-linux-gnu`. It passes `truss check` for all three and has been run on x86-64 Linux.
