"""Выкладка демо-стенда на Hugging Face Spaces.

    hf auth login                                   # один раз, токен с правом write
    backend\\.venv\\Scripts\\python.exe deploy\\hf_space.py <пользователь>/<имя-space>

Берёт файлы из git (что в репозитории — то и на стенде) и deploy/data/case.xlsx, если он есть,
создаёт Space (Docker) при первом запуске и загружает всё одним коммитом. Файлы, которых больше нет
в репозитории, из Space удаляются. Ключ модели в код не попадает: его задают в настройках Space
(Settings → Variables and secrets → секрет LLM_API_KEY).
"""

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from huggingface_hub import HfApi

ROOT = Path(__file__).resolve().parent.parent
# На стенде нужны только сборка и код; тесты, примеры и картинки — нет
SKIP = ("backend/tests/", "examples/", "thumbnail_")

SPACE_README = """---
title: Цифровой паспорт КРС
emoji: 🐄
colorFrom: green
colorTo: blue
sdk: docker
app_port: 7860
pinned: false
short_description: Единая история каждой коровы молочного комплекса
---

# Цифровой паспорт КРС — демо-стенд

Код и описание: {github}

Вход: выберите роль на первой странице (пароль демо-пользователей — `demo1234`).
База создаётся заново при каждом запуске стенда.
"""


def main() -> None:
    if len(sys.argv) != 2 or "/" not in sys.argv[1]:
        sys.exit(__doc__)
    repo_id = sys.argv[1]
    files = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.split("\n")
    files = [f for f in files if f and not f.startswith(SKIP) and f != "README.md"]
    github = subprocess.run(["git", "remote", "get-url", "origin"], cwd=ROOT, capture_output=True, text=True).stdout.strip()

    with tempfile.TemporaryDirectory() as tmp:
        stage = Path(tmp)
        for name in files:
            target = stage / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / name, target)
        case = ROOT / "deploy" / "data" / "case.xlsx"
        if case.is_file():
            (stage / "deploy" / "data").mkdir(parents=True, exist_ok=True)
            shutil.copy2(case, stage / "deploy" / "data" / "case.xlsx")
        (stage / "README.md").write_text(SPACE_README.format(github=github.removesuffix(".git")), encoding="utf-8")

        api = HfApi()
        api.create_repo(repo_id, repo_type="space", space_sdk="docker", exist_ok=True)
        api.upload_folder(
            folder_path=stage,
            repo_id=repo_id,
            repo_type="space",
            commit_message="Демо-стенд из " + subprocess.run(
                ["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True
            ).stdout.strip(),
            delete_patterns="*",
        )
    host = repo_id.replace("/", "-").replace("_", "-").replace(".", "-").lower()
    print(f"Space: https://huggingface.co/spaces/{repo_id}")
    print(f"Сайт:  https://{host}.hf.space  (сборка занимает 5–10 минут)")
    print(f"Файлов: {len(files)}, данные кейса: {'да' if case.is_file() else 'нет (демо-стадо)'}")


if __name__ == "__main__":
    main()
