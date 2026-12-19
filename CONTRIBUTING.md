# Contributing

Prediction Lab is a public research project for simulated trading. Keep any proposed execution changes paper-only.

1. Fork or clone the repository and create a topic branch.
2. Make focused changes with regression tests, especially tests that exercise the full simulated order and settlement path.
3. Run `python -m unittest discover -v` using the project's virtual environment.
4. Describe the change, test evidence, and any limitations in your pull request.

For an issue, include the version, OS, steps to reproduce, expected and actual behavior, and relevant **sanitized** System health messages. Remove wallet history, personal details, credentials, CSV records and database files before posting. Report data-feed or no-trade symptoms with the current decision reason and feed state.

Do not claim profitability without independent, prospective validation. Do not submit real-money execution or credential-handling features.
