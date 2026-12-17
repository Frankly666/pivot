"""Export only the audited standard-library CLI and its operator instructions."""

import argparse
from pathlib import Path
from zipfile import ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
SKILL = "pivot-super-agent"


def package(destination: Path) -> None:
    files = {
        "SKILL.md": ROOT / "skills" / SKILL / "SKILL.md",
        "scripts/pivot_im/config.py": ROOT / "pivot_im" / "config.py",
        "scripts/pivot_im/super_agent.py": ROOT / "pivot_im" / "super_agent.py",
    }
    content = {
        "scripts/__main__.py": b"from pivot_im.super_agent import main\nraise SystemExit(main())\n",
        "scripts/pivot_im/__init__.py": b"",
    }
    for name, path in files.items():
        if path.resolve(strict=True) != path or not path.is_file():
            raise ValueError("Only unlinked source files are allowed.")
        content[name] = path.read_bytes()
    destination.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(destination, "x") as archive:
        for name, data in sorted(content.items()):
            member = ZipInfo(f"{SKILL}/{name}")
            member.create_system = 3
            member.external_attr = 0o100644 << 16
            archive.writestr(member, data)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="制作便携 Skill 包。仅写入新文件，不覆盖、不安装。")
    parser.add_argument("destination", type=Path)
    package(parser.parse_args().destination)
