"""Upstage 호출: Solar Pro 4(추론), Document Parse(문서→텍스트), Studio 에이전트(v2/responses). 작성 Mia(윤승미)

패키지(korean-tax-audit-mcp)에서는 .env 자동 읽기를 하지 않는다 — 환경변수(UPSTAGE_API_KEY)만 읽는다.
"""
import json, os, ssl, time, uuid, urllib.request
import math
import subprocess
import sys
from pathlib import Path

from ...engine import errors
from ...security import bounded_read

CTX = ssl.create_default_context()  # 기본 TLS 검증 유지
BASE = "https://api.upstage.ai"
MAX_PDF_PAGES = 500
DEFAULT_PDF_PARSE_TIMEOUT = 15.0


class _PdfLimit(ValueError):
    """PDF 작업 프로세스에서 호출자에게 전달할 오류."""


class _PdfTextLimit(BaseException):
    """pypdf의 양식 객체 추출 오류 복구를 지나 텍스트 추출을 중단한다."""


def _key():
    k = os.environ.get("UPSTAGE_API_KEY")
    if not k: raise RuntimeError("UPSTAGE_API_KEY 환경변수가 설정되지 않았습니다 (console.upstage.ai)")
    return k


def _req(method, url, body=None, headers=None, timeout=120, raw=None):
    h = {"Authorization": "Bearer " + _key()}
    if body is not None: h["Content-Type"] = "application/json"; raw = json.dumps(body).encode()
    h.update(headers or {})
    r = urllib.request.Request(url, method=method, headers=h, data=raw)
    with errors.external_lookup(), urllib.request.urlopen(r, context=CTX, timeout=timeout) as res:
        return json.loads(bounded_read(res))


def chat(prompt, system=None, max_tokens=2000, model="solar-pro4", json_mode=False):
    msgs = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": prompt}]
    body = {"model": model, "temperature": 0, "max_tokens": max_tokens, "messages": msgs}
    if json_mode: body["response_format"] = {"type": "json_object"}
    for i in range(3):
        try:
            return _req("POST", BASE + "/v1/chat/completions", body)["choices"][0]["message"]["content"].strip()
        except Exception:
            if i == 2: raise
            time.sleep(2 * (i + 1))


def repair_json(t):
    """끊기거나 조금 틀린 JSON을 마지막 완결 지점까지 살린다."""
    t = t[t.find("{"):] if "{" in t else t
    try: return json.loads(t)
    except Exception: pass
    for cut in range(len(t), 0, -1):
        if t[cut - 1] not in "}]\"0123456789el": continue
        s = t[:cut]; stack, q, esc = [], False, False
        for ch in s:
            if q:
                esc = (ch == "\\" and not esc)
                if ch == '"' and not esc: q = False
                continue
            if ch == '"': q = True
            elif ch in "{[": stack.append("}" if ch == "{" else "]")
            elif ch in "}]" and stack: stack.pop()
        if q: continue
        try: return json.loads(s.rstrip(", \n") + "".join(reversed(stack)))
        except Exception: continue
    raise ValueError("JSON 복구 실패")


def chat_json(prompt, system=None, max_tokens=2000):
    with errors.external_lookup():
        t = chat(prompt + "\n\n출력은 들여쓰기 없는 한 줄 JSON.", system, max_tokens, json_mode=True)
        try: return json.loads(t)
        except Exception: return repair_json(t)


def _pdf_data(path):
    from ...security import bounded_read, input_file, MAX_FILE_BYTES

    path = input_file(path, {".pdf"})
    with path.open("rb") as stream:
        data = bounded_read(stream, MAX_FILE_BYTES)
    if not data.startswith(b"%PDF-"):
        raise ValueError("PDF 헤더가 올바르지 않습니다")
    return data


def _pdf_reader(data):
    from io import BytesIO

    try:
        from pypdf import PdfReader
    except ImportError:
        raise _PdfLimit("PDF 처리에 pypdf 설치가 필요합니다") from None

    reader = PdfReader(BytesIO(data))
    # len(reader.pages)는 페이지 트리를 펼친다. 선언된 쪽수를 먼저 확인한다.
    declared_pages = reader.root_object["/Pages"]["/Count"]
    if not isinstance(declared_pages, int) or declared_pages < 0:
        raise _PdfLimit("PDF에 선언된 페이지 수가 올바르지 않습니다")
    if declared_pages > MAX_PDF_PAGES or len(reader.pages) > MAX_PDF_PAGES:
        raise _PdfLimit("PDF 페이지 수 상한(500쪽)을 초과했습니다")
    return reader


def _extract_pdf_text(reader, max_chars):
    pieces = []
    remaining = max_chars

    def charge(text, *_):
        nonlocal remaining
        remaining -= len(text)
        if remaining < 0:
            raise _PdfTextLimit

    try:
        if not remaining:
            return ""
        for page in reader.pages:
            separator = bool(pieces)
            if separator:
                remaining -= 1
            page_budget = remaining
            text = page.extract_text(visitor_text=charge)
            # 반환값을 기준으로 페이지 사이 줄바꿈까지 포함해 다시 계산한다.
            remaining = page_budget - len(text or "")
            if remaining < 0:
                raise _PdfTextLimit
            if text:
                pieces.append(text)
                if remaining == 0:
                    break
            elif separator:
                remaining += 1
    except _PdfTextLimit:
        raise _PdfLimit(f"PDF 추출 텍스트 길이 상한({max_chars:,}자)을 초과했습니다") from None
    return "\n".join(pieces)


def _pdf_worker():
    try:
        reader = _pdf_reader(sys.stdin.buffer.read())
        max_chars = int(sys.argv[1])
        text = _extract_pdf_text(reader, max_chars) if max_chars >= 0 else ""
        result = {"text": text}
    except _PdfLimit as exc:
        result = {"error": str(exc)}
    except MemoryError:
        result = {"error": "PDF 처리에 필요한 메모리가 부족합니다"}
    except Exception:
        result = {"error": "PDF를 읽을 수 없습니다. 문서 형식을 확인하세요"}
    print(json.dumps(result))


def _parse_pdf(data, max_chars=-1):
    try:
        timeout = float(os.environ.get("KTCM_PDF_PARSE_TIMEOUT", DEFAULT_PDF_PARSE_TIMEOUT))
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError
    except ValueError:
        raise ValueError("KTCM_PDF_PARSE_TIMEOUT은 0보다 큰 유한한 초 단위 숫자여야 합니다") from None

    # 시간 초과 시 subprocess.run이 작업 프로세스를 종료하고 회수한다.
    try:
        process = subprocess.run(
            [sys.executable, "-B", "-c", f"from {__name__} import _pdf_worker; _pdf_worker()", str(max_chars)],
            cwd=Path(__file__).resolve().parents[3],
            input=data, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            timeout=timeout, check=True,
        )
    except subprocess.TimeoutExpired:
        raise ValueError(f"PDF 파싱 시간 상한({timeout:g}초)을 초과했습니다") from None
    except (OSError, subprocess.CalledProcessError):
        raise ValueError("PDF 파싱 작업을 완료할 수 없습니다") from None
    result = json.loads(process.stdout)
    if "error" in result:
        raise ValueError(result["error"])
    return result["text"]


def _multipart(fields, files):
    b = uuid.uuid4().hex; out = b""
    for k, v in fields.items():
        out += f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
    for k, p in files.items():
        data = _pdf_data(p)
        _parse_pdf(data)
        filename = "document.pdf"
        out += f'--{b}\r\nContent-Disposition: form-data; name="{k}"; filename="{filename}"\r\nContent-Type: application/octet-stream\r\n\r\n'.encode() + data + b"\r\n"
    return out + f"--{b}--\r\n".encode(), f"multipart/form-data; boundary={b}"


def parse(path):
    """Document Parse로 PDF·이미지·오피스 문서를 마크다운 텍스트로.

    UPSTAGE_API_KEY가 필요하다(console.upstage.ai에서 발급). 결과는 '사람 확인 필요'.
    """
    raw, ct = _multipart({"model": "document-parse", "output_formats": '["markdown"]', "ocr": "auto"}, {"document": path})
    d = _req("POST", BASE + "/v1/document-digitization", headers={"Content-Type": ct}, raw=raw, timeout=300)
    return d.get("content", {}).get("markdown") or d.get("content", {}).get("text", "")


def extract_text_local(path, max_chars=20000):
    """pypdf로 PDF에서 텍스트를 로컬 추출한다(key 없이 host_ai 모드에서 사용).

    추출 텍스트가 max_chars(기본 20,000자)를 넘으면 중단한다. 스캔 이미지 PDF 등 텍스트가
    거의 없는 경우 빈 문자열 또는 극소량만 반환한다 — 이 경우 호출 측에서 스캔 PDF
    안내를 내보낸다.
    """
    return _parse_pdf(_pdf_data(path), max(0, max_chars))
