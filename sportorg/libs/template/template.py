import base64
import datetime
import gzip
import locale
import os
import subprocess
import tempfile

import dateutil.parser
from jinja2 import Environment, FileSystemLoader, Template


def to_hhmmss(value, fmt=None):
    """value = 1/1000 s"""
    if value is None:
        return ""
    if not fmt:
        fmt = "%H:%M:%S"
    dt = datetime.datetime(
        2000,
        1,
        1,
        value // 3600000 % 24,
        (value % 3600000) // 60000,
        (value % 60000) // 1000,
        (value % 1000) * 10,
    )
    return dt.strftime(fmt)


def date(value, fmt=None):
    if not value:
        return ""
    if not fmt:
        fmt = "%d.%m.%Y"
    return dateutil.parser.parse(value).strftime(fmt)


def finalize(thing):
    return thing if thing else ""


def get_text_from_path(path, **kwargs):
    custom_encoding = locale.getdefaultlocale()[1] or "utf-8"
    with open(path, errors="ignore") as f:
        html = f.read().encode(custom_encoding, "ignore").decode(errors="ignore")

    template = Template(html, finalize=finalize)
    return template.render(**kwargs)


def compress(data: str) -> str:
    return base64.b64encode(gzip.compress(data.encode())).decode()


def get_text_from_template(searchpath: str, path: str, **kwargs):
    env = Environment(loader=FileSystemLoader(searchpath), finalize=finalize)
    env.filters["tohhmmss"] = to_hhmmss
    env.filters["date"] = date
    env.filters["compress"] = compress
    env.policies["json.dumps_kwargs"]["ensure_ascii"] = False
    template = env.get_template(path)

    ret = template.render(**kwargs)

    if path.endswith(".py"):
        ret = get_html_from_python(ret)

    return  ret


def get_html_from_python(python_code):
    with tempfile.NamedTemporaryFile(
            mode="w", suffix=".py", delete=False, encoding="utf-8"
    ) as tmp_file:
        tmp_file.write(python_code)
        tmp_path = tmp_file.name
    try:
        completed_process = subprocess.run(
            ["python", tmp_path], capture_output=True, text=True, encoding="utf-8"
        )
        ret = completed_process.stdout
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)

    return ret