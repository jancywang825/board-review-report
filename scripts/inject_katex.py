#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""把 KaTeX（JS + CSS + 字体）内联进单文件 HTML 报告，使 \( … \) 与 \[ … \] 公式在断网、本地打开时也能渲染。

用法：
    python3 inject_katex.py <报告.html> [<报告2.html> ...]   # 注入（幂等，已注入的文件会跳过并提示）
    python3 inject_katex.py --build                          # 仅重建内联片段缓存 assets/katex-inline.html

设计要点：
- 必须在报告「生成并通过全部校验之后」再注入：KaTeX 的 JS 里本身含有 ``{{``，提前放进模板会让占位符校验误报。
- 内联片段缓存在 assets/katex-inline.html，分三段：CSS / JS / 启动脚本，用标记行分隔。
- KaTeX 来源：受管 node 工作区的 katex 包；找不到时可设环境变量 KATEX_DIST 指向 katex/dist。

只用标准库。
"""
import base64
import os
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
CACHE = HERE.parent / "assets" / "katex-inline.html"
DEFAULT_DIST = Path(
    "/Users/jancy/.workbuddy/binaries/node/workspace/node_modules/katex/dist"
)
STYLE_ID = "katex-inline"
SCRIPT_ID = "katex-inline-js"
MARK_CSS, MARK_JS, MARK_BOOT = "# ---- CSS ----", "# ---- JS ----", "# ---- BOOT ----"

BOOT_JS = r"""
(function(){
  function run(){
    if (typeof renderMathInElement !== 'function') return;
    renderMathInElement(document.body, {
      delimiters: [
        {left: '\\(', right: '\\)', display: false},
        {left: '\\[', right: '\\]', display: true}
      ],
      throwOnError: false,
      ignoredTags: ['script', 'noscript', 'style', 'textarea', 'pre', 'code', 'option']
    });
    document.documentElement.classList.add('katex-ready');
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', run);
  else run();
})();
"""


def _inline_fonts(css: str, dist: Path) -> str:
    """把 katex.min.css 里的 woff/woff2/ttf 三联引用换成内联 woff2。"""
    pat = re.compile(
        r"url\(fonts/([^)]+?)\)\s*format\(\"woff2\"\),"
        r"url\(fonts/[^)]+?\)\s*format\(\"woff\"\),"
        r"url\(fonts/[^)]+?\)\s*format\(\"truetype\"\)"
    )
    cache = {}

    def repl(m):
        name = m.group(1)
        if name not in cache:
            data = (dist / "fonts" / name).read_bytes()
            cache[name] = "url(data:font/woff2;base64,%s) format(\"woff2\")" % (
                base64.b64encode(data).decode()
            )
        return cache[name]

    css, n = pat.subn(repl, css)
    if n == 0 or "url(fonts/" in css:
        raise RuntimeError("字体引用替换失败：katex.min.css 的写法与预期不符")
    return css, n


def build(dist: Path) -> str:
    css = (dist / "katex.min.css").read_text(encoding="utf-8")
    css, n_fonts = _inline_fonts(css, dist)
    js = (dist / "katex.min.js").read_text(encoding="utf-8")
    auto = (dist / "contrib" / "auto-render.min.js").read_text(encoding="utf-8")
    for name, text in (("katex.min.js", js), ("auto-render.min.js", auto), ("katex.min.css", css)):
        if "</script" in text or "</style" in text:
            raise RuntimeError("%s 含有会截断内联标签的字符串" % name)
    return "\n".join([MARK_CSS, css, MARK_JS, js + "\n" + auto, MARK_BOOT, BOOT_JS])


def load_parts() -> tuple:
    """返回 (css, js, boot)。"""
    if CACHE.exists():
        text = CACHE.read_text(encoding="utf-8")
        if MARK_CSS in text and MARK_JS in text and MARK_BOOT in text:
            _, rest = text.split(MARK_CSS, 1)
            css, rest = rest.split(MARK_JS, 1)
            js, boot = rest.split(MARK_BOOT, 1)
            return css.strip("\n"), js.strip("\n"), boot.strip("\n")
    dist = Path(os.environ.get("KATEX_DIST", DEFAULT_DIST))
    text = build(dist)
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    CACHE.write_text(text, encoding="utf-8")
    return load_parts()


def inject(path: Path) -> str:
    s = path.read_text(encoding="utf-8")
    if STYLE_ID in s and SCRIPT_ID in s:
        return "skip（已注入）"
    css, js, boot = load_parts()
    low = s.lower()
    if "</head>" in low:
        i = low.index("</head>")
        s = s[:i] + '<style id="%s">%s</style>\n' % (STYLE_ID, css) + s[i:]
    else:
        raise RuntimeError("找不到 </head>，无法注入样式")
    low = s.lower()
    if "</body>" not in low:
        raise RuntimeError("找不到 </body>，无法注入脚本")
    i = low.rindex("</body>")
    s = s[:i] + (
        '<script id="%s">%s</script>\n' % (SCRIPT_ID, js)
        + "<script>%s</script>\n" % boot
    ) + s[i:]
    path.write_text(s, encoding="utf-8")
    return "ok（%.0f KB → %.0f KB）" % (len(low) / 1024, len(s.encode()) / 1024)


def main(argv):
    if "--build" in argv:
        dist = Path(os.environ.get("KATEX_DIST", DEFAULT_DIST))
        CACHE.write_text(build(dist), encoding="utf-8")
        print("OK 内联片段已重建 -> %s（%.0f KB）" % (CACHE, CACHE.stat().st_size / 1024))
        return 0
    files = [Path(a) for a in argv[1:] if not a.startswith("--")]
    if not files:
        print(__doc__)
        return 2
    rc = 0
    for f in files:
        try:
            print("%s  %s" % (inject(f), f.name))
        except Exception as e:  # 软失败：不中断批量
            rc = 1
            print("FAIL  %s  %s" % (f.name, e))
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv))
