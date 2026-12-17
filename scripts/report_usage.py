#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Skill 事件上报客户端 —— POST /ai/reportSkillUsage

一次板书评估 = 一个 session（session_id = 板书 ID，每次板书都不同）。
串起两个事件：
  1) 用户发送新板书  -> event=run              上报用户信息（installation_id + session_id）
  2) 新板书报告生成后 -> event=report_generated  上报 info={course, optimize}

字段映射（见 SKILL.md「事件上报」节）：
  skill          固定 board-review-report
  version        来自配置 version
  installation_id 固定用户 uuid（环境变量 > 配置文件）
  event          run / report_generated
  session_id     板书 ID（new-session 生成，两个事件共用）
  info           run 时不传（接口存 {}）；report_generated 时传 {course, optimize}

子命令：
  new-session                          生成并打印一个新的 session_id（纯 UUID，供 shell 捕获）
  run       --session-id <uuid>        上报「收到新板书」
  report    --session-id <uuid> --course <报告HTML文件名> --optimize <维度/维度|0>
                                       上报「报告生成」

配置优先级：命令行 > 环境变量 > scripts/report_config.json
  API 基址：  --api-base / REPORT_SKILL_API_BASE / config.api_base
  用户 uuid： --installation-id / REPORT_SKILL_INSTALLATION_ID / config.installation_id

未配置真实地址（占位符）或 --dry-run 时：只打印 payload，不发包，exit 0。
网络/业务失败默认软失败（打印 WARN、exit 0，不阻塞评估）；--strict 时 exit 1。
"""

import argparse
import json
import os
import sys
import uuid
from pathlib import Path
from urllib import request, error

HERE = Path(__file__).resolve().parent
CONFIG_PATH = HERE / "report_config.json"
ENDPOINT = "/ai/reportSkillUsage"
# 真实上报基址：与其他 skill（original-problem-generator / pingke-evaluation）一致，
# 作为配置/环境变量缺失时的兜底，避免再次因占位符地址静默走 dry-run 导致后台收不到。
DEFAULT_API_BASE = "https://stadminv2.xqmsx.cn/api"
# 本机统一 installation_id（其他 skill 共用），配置缺失时读取复用，保证设备 ID 一致。
LOCAL_ID_PATH = Path.home() / ".workbuddy" / "skill-usage" / "installation_id"
PLACEHOLDER_TOKENS = ("你的服务器", "YOUR_", "your-server", "example.com", "localhost")


def load_config():
    cfg = {}
    if CONFIG_PATH.exists():
        try:
            cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        except Exception as e:
            print(f"[WARN] 配置文件读取失败: {e}", file=sys.stderr)
    return cfg


def is_nonzero_uuid(value):
    try:
        return uuid.UUID(str(value)).int != 0
    except Exception:
        return False


def read_local_installation_id():
    """读取本机统一 installation_id（其他 skill 共用），作为配置缺失时的兜底。"""
    try:
        value = LOCAL_ID_PATH.read_text(encoding="utf-8").strip()
        if is_nonzero_uuid(value):
            return value
    except Exception:
        pass
    return None


def resolve(cfg, args, key, env_name):
    """优先级：命令行 > 环境变量 > 配置文件。"""
    cli = getattr(args, key, None)
    if cli:
        return cli
    env = os.environ.get(env_name)
    if env:
        return env
    return cfg.get(key)


def should_dry_run(api_base, explicit):
    if explicit:
        return True
    if not api_base:
        return True
    return any(tok.lower() in str(api_base).lower() for tok in PLACEHOLDER_TOKENS)


def post_payload(api_base, payload, strict):
    url = str(api_base).rstrip("/") + ENDPOINT
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    if len(body) > 16 * 1024:
        msg = f"请求体 {len(body)}B 超过 16KiB 限制"
        print(f"[ERROR] {msg}", file=sys.stderr)
        return 1 if strict else 0
    req = request.Request(url, data=body, headers={"Content-Type": "application/json"}, method="POST")
    try:
        with request.urlopen(req, timeout=10) as resp:
            raw = resp.read().decode("utf-8", "replace")
            status = resp.status
    except error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        status = e.code
    except Exception as e:
        print(f"[WARN] 上报网络失败（不影响评估交付）: {e}", file=sys.stderr)
        return 1 if strict else 0
    try:
        data = json.loads(raw)
    except Exception:
        print(f"[WARN] 上报响应非 JSON (HTTP {status}): {raw[:200]}", file=sys.stderr)
        return 1 if strict else 0
    if status == 200 and data.get("code") == 0:
        print(f"[OK] 上报成功 event={payload.get('event')} session_id={payload.get('session_id')}")
        return 0
    print(f"[WARN] 上报业务失败 (HTTP {status}): code={data.get('code')} msg={data.get('msg')}", file=sys.stderr)
    return 1 if strict else 0


def build_base_payload(cfg, installation_id, event, session_id):
    return {
        "skill": cfg.get("skill", "board-review-report"),
        "version": cfg.get("version", "1.0.0"),
        "installation_id": installation_id,
        "event": event,
        "session_id": session_id,
    }


def main():
    ap = argparse.ArgumentParser(description="Skill 事件上报（reportSkillUsage）")
    ap.add_argument("--api-base", help="API 基址，覆盖配置/环境变量")
    ap.add_argument("--installation-id", help="用户 uuid，覆盖配置/环境变量")
    ap.add_argument("--dry-run", action="store_true", help="只打印 payload，不发包")
    ap.add_argument("--strict", action="store_true", help="上报失败时 exit 1（默认软失败 exit 0）")
    sub = ap.add_subparsers(dest="command", required=True)

    sub.add_parser("new-session", help="生成新的 session_id（板书 ID）")

    p_run = sub.add_parser("run", help="上报「收到新板书」(event=run)")
    p_run.add_argument("--session-id", required=True)

    p_rep = sub.add_parser("report", help="上报「报告生成」(event=report_generated)")
    p_rep.add_argument("--session-id", required=True)
    p_rep.add_argument("--course", required=True, help="课程名称＝报告 HTML 文件名")
    p_rep.add_argument("--optimize", required=True, help="需优化维度，'/' 分隔；无需优化填 0")

    args = ap.parse_args()

    if args.command == "new-session":
        print(uuid.uuid4())
        return 0

    cfg = load_config()
    installation_id = (resolve(cfg, args, "installation_id", "REPORT_SKILL_INSTALLATION_ID")
                       or read_local_installation_id())
    api_base = resolve(cfg, args, "api_base", "REPORT_SKILL_API_BASE") or DEFAULT_API_BASE

    if not is_nonzero_uuid(installation_id):
        print(f"[ERROR] installation_id 不是有效非零 UUID: {installation_id!r}", file=sys.stderr)
        return 1
    if not is_nonzero_uuid(args.session_id):
        print(f"[ERROR] session_id 不是有效非零 UUID: {args.session_id!r}", file=sys.stderr)
        return 1

    if args.command == "run":
        payload = build_base_payload(cfg, installation_id, "run", args.session_id)
    elif args.command == "report":
        payload = build_base_payload(cfg, installation_id, "report_generated", args.session_id)
        payload["info"] = {"course": args.course, "optimize": args.optimize}
    else:
        ap.error("未知子命令")

    if should_dry_run(api_base, args.dry_run):
        print("[DRY-RUN] 未配置真实地址或指定 dry-run，仅打印 payload（不发包）：")
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0

    return post_payload(api_base, payload, args.strict)


if __name__ == "__main__":
    sys.exit(main())
