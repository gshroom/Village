"""One-time local setup; API credentials never pass through the browser."""
from __future__ import annotations

import argparse
import getpass
import os
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parent


PROVIDERS = {
    "gemini": {
        "label": "Google Gemini", "key": "GEMINI_API_KEY",
        "model": "GEMINI_IMAGE_MODEL", "default_model": "gemini-nano-banana-2.1",
        "url": "https://aistudio.google.com/apikey", "setup": "setup_gemini.cmd",
    },
    "openai": {
        "label": "OpenAI", "key": "OPENAI_API_KEY",
        "model": "OPENAI_IMAGE_MODEL", "default_model": "gpt-image-2.5-flare",
        "url": "https://platform.openai.com/api-keys", "setup": "setup_ai.cmd",
    },
}


def _entry_name(line):
    name = line.partition("=")[0].strip()
    if name.startswith("export "):
        name = name[7:].strip()
    return name


def main(argv=None):
    parser = argparse.ArgumentParser(description="AI 집 이미지 API 키를 이 PC에 설정합니다.")
    parser.add_argument("--provider", choices=tuple(PROVIDERS), default="openai")
    args = parser.parse_args(argv)
    provider = PROVIDERS[args.provider]
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    print("\n오행 마을 — 사진 / 영상 저장 설정 (" + provider["label"] + ")\n")
    print("1. " + provider["label"] + "에서 이미지 생성에 사용할 API 키를 준비해 주세요.")
    print("   " + provider["url"])
    if args.provider == "gemini":
        print("   Google AI Studio에서 키를 만들고, 같은 프로젝트의 결제 설정을 완료하세요.")
    print("2. 아래에 키를 붙여 넣고 Enter를 누르세요. 입력한 키는 화면에 표시되지 않아요.")
    print("   API 사용량에 따라 비용이 발생할 수 있어요. 키는 이 PC의 .env에만 저장해요.\n")
    target = ROOT / ".env"
    existing = target.read_text(encoding="utf-8-sig") if target.is_file() else ""
    try:
        key = getpass.getpass(provider["label"] + " API key (건너뛰려면 Enter): ").strip()
    except (KeyboardInterrupt, EOFError):
        print("\n키 설정을 취소했어요. 기존 설정은 그대로예요.")
        return 0
    if key:
        if not key.isascii() or any(ch.isspace() for ch in key) or len(key) < 16:
            print("API 키 형식을 확인해 주세요. 공백이나 줄바꿈 없이 키 전체를 붙여 넣어 주세요.")
            return 1
        replaced = {provider["key"], "AI_IMAGE_PROVIDER"}
        lines = [line for line in existing.splitlines() if _entry_name(line) not in replaced]
        if not any(_entry_name(line) == provider["model"] for line in lines):
            lines.append(provider["model"] + "=" + provider["default_model"])
        lines.extend(["AI_IMAGE_PROVIDER=" + args.provider, provider["key"] + "=" + key])
        descriptor, temporary = tempfile.mkstemp(prefix=".env-", dir=ROOT)
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as output:
                output.write("\n".join(lines) + "\n")
            os.chmod(temporary, 0o600)
            os.replace(temporary, target)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
        print("\n" + provider["label"] + " 연결 설정을 저장했어요.")
        print("키가 유효한지는 결과 화면에서 ‘사진 저장’을 눌렀을 때 확인해요.")
    else:
        print("\n키 설정을 건너뛰었어요. 기존 .env 또는 환경 변수 설정을 사용해요.")
    try:
        import imageio_ffmpeg
        ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
        if not Path(ffmpeg).is_file():
            raise RuntimeError("FFmpeg missing")
        print("동영상 저장 도구가 준비됐어요.")
    except Exception:
        print("동영상 저장 도구를 확인하지 못했어요. " + provider["setup"] + "를 다시 실행해 주세요.")
    if args.provider == "gemini":
        try:
            from PIL import Image
            print("사진 저장 도구가 준비됐어요.")
        except ImportError:
            print("사진 저장 도구를 확인하지 못했어요. setup_gemini.cmd를 다시 실행해 주세요.")
    print("\nstart_web_server.cmd를 실행하면 체험 페이지가 열려요.")
    print("처음 도구를 설치했다면 실행 중인 서버를 종료하고 다시 열어 주세요.")
    print("브라우저에서 Ctrl+F5를 눌러 새 화면과 연결 설정을 불러오세요.")
    print("키가 든 .env 파일은 다른 사람에게 보내지 마세요.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
