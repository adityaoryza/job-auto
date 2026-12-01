# Contributing to Job-Auto Studio

Thank you for your interest in contributing to **Job-Auto Studio**!

## Development Setup

```bash
git clone https://github.com/adityaoryza/job-auto.git
cd job-auto
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## Running Verification & Tests

Before opening a pull request, please ensure all offline checks pass:

```bash
python3 job_auto.py --selftest
python3 -m unittest discover -s tests -v
```

## Adding a New Platform Adapter

1. Create a new adapter module in `jobauto/platforms/` inheriting from `PlatformAdapter` in `jobauto/platforms/base.py`.
2. Implement `search(...)` returning normalized `JobPosting` objects and `prepare_apply(...)` for human-in-the-loop form pre-filling.
3. Register the adapter in `jobauto/platforms/__init__.py` and add its display metadata to `PLATFORM_META` in `jobauto/studio_ui.html`.
4. Add offline unit tests in `tests/test_jobauto.py`.

## Project Guidelines

- **Python 3.10+ Compatibility**: Avoid syntax introduced only in Python 3.12+ (such as backslashes inside f-string expressions).
- **Human-in-the-Loop Safety**: Never auto-submit job applications and never add code to bypass CAPTCHAs or anti-bot gates.
- **Local-First Privacy**: Never commit personal profiles (`profile.json`, `profiles/`), resumes (`resumes/`), databases (`data/`), or browser auth state (`.auth/`).
- **UI Standards**: Do not use native browser dialogs (`alert()`, `confirm()`, `prompt()`); use custom modals and toasts in `jobauto/studio_ui.html`.
