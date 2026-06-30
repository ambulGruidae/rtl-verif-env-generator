# RTL Verification Environment Generator

Codex skill for generating generic Python/pytest verification environments from RTL directories and a specified top module.

## Install

Clone this repository into your Codex skills directory:

```bash
mkdir -p ~/.codex/skills
git clone <repo-url> ~/.codex/skills/rtl-verif-env-generator
```

## Contents

- `SKILL.md`: Codex skill instructions.
- `USAGE.md`: User-facing workflow notes.
- `scripts/generate_env.py`: Environment generator.
- `agents/openai.yaml`: Skill UI metadata.

## Notes

Generated DUT packages, waveform files, coverage files, and pytest output are not part of this skill repository.
