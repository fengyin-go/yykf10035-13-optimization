"""批量送审全流程验证脚本：北线三站送审、更正冲突、断线重试、汇总一致性。

运行：cd backend && .venv/bin/python scripts/verify_submission_flow.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.services import SERVICES  # noqa: E402
from app.store import store  # noqa: E402

quality = SERVICES["quality"]
notification = SERVICES["notification"]

FAILED: list[str] = []


def check(label: str, condition: bool, detail: str = "") -> None:
    mark = "PASS" if condition else "FAIL"
    print(f"[{mark}] {label}" + (f" — {detail}" if detail else ""))
    if not condition:
        FAILED.append(label)


def notices_of(station: str) -> list[dict]:
    return [r for r in store.rows("notification") if r.get("站点代码") == station]


# 1. 北线低分站点扫描 -------------------------------------------------
north = quality.low_score_stations(line="北线")
check("北线有三个低分站点", len(north) == 3,
      ",".join(f"{s['station_code']}={s['score']}" for s in north))
check("低分站点均低于60分", all(s["score"] < 60 for s in north))
A, B, C = "ZBAA", "ZLXY", "ZYTX"

# 2. 值班员多选北线站点一次提交（先办 A、B，C 待送） -------------------
prep = quality.prepare_submissions([A, B, C])
check("一次开具三张凭据", all(r["处理"] == "新开具" for r in prep["results"]))
ticket = {r["站点代码"]: r["单号"] for r in prep["results"]}

sub = quality.submit_submissions(station_codes=[A, B])
check("A、B 已送气象中心审核",
      all(r["status"] == "待审核" for r in sub["results"]))
check("C 仍未送审", quality.find_submission(ticket[C])["status"] == "待送审")
check("A、B 各生成一条待审核提醒", len(notices_of(A)) == 1 and len(notices_of(B)) == 1)
check("提醒收件方登记为气象中心",
      all(n["发布范围"] == "气象中心" for n in notices_of(A) + notices_of(B)))

# 3. 气象中心核准 A、B（预警发布按凭据校验） ---------------------------
notice_a = notices_of(A)[0]
entry, msg = notification.run_action(notice_a["id"], "审核发布")
check("A 的送审经凭据校验后核准", entry is not None and entry["status"] == "已发布", msg)
check("A 凭据登记为已送达", quality.find_submission(ticket[A])["status"] == "已送达")
check("A 的渠道确认尚未办结", notices_of(A)[0]["接收确认"] == "待确认")
notice_b = notices_of(B)[0]
entry, msg = notification.run_action(notice_b["id"], "审核发布")
check("B 的送审核准发布", entry is not None and entry["status"] == "已发布", msg)

# 篡改收件方后核准应被凭据校验拦下 ------------------------------------
notice_b["发布范围"] = "签派中心"
entry, msg = notification.run_action(notice_b["id"], "审核发布")
check("重复核准/收件方不符被拦截", entry is None, msg)
notice_b["发布范围"] = "气象中心"

# 4. A 渠道确认未办结时，评分负责人提交 65 分更正（冲突） ---------------
result, msg = quality.correct_score(A, 65.0)
check("更正检测出与渠道确认的冲突", result["冲突"] is True, msg)
old_notice = store.find("notification", notice_a["id"])
check("原发布记录保留原评分", old_notice["评分"] == 50.0)
check("原发布记录保留当时接收范围", old_notice["发布范围"] == "气象中心")
check("原发布记录状态不变仍可回查", old_notice["status"] == "已发布")
corr_notice = [n for n in notices_of(A) if n["id"] != notice_a["id"]]
check("更正另起一条送审提醒", len(corr_notice) == 1)
check("A65 按更正送出待审核", corr_notice[0]["评分"] == 65.0
      and corr_notice[0]["status"] == "待审核")
check("不为 A65 发低分警告", "低分" not in corr_notice[0]["预警内容"]
      and "更正" in corr_notice[0]["预警内容"], corr_notice[0]["预警内容"])
check("更正凭据登记更正来源",
      quality.find_submission(result["更正凭据"]["单号"])["更正自"] == ticket[A])

# 5. A 的更正不影响 B、C 的送审权 --------------------------------------
check("B 凭据不受 A 更正影响", quality.find_submission(ticket[B])["status"] == "已送达")
check("B 发布记录不受 A 更正影响", notices_of(B)[0]["status"] == "已发布"
      and notices_of(B)[0]["评分"] == 40.0)
check("C 凭据不受 A 更正影响", quality.find_submission(ticket[C])["status"] == "待送审")

# 6. 断线重试：已送站沿用单号，C 单独接续 -------------------------------
corr_ticket = result["更正凭据"]["单号"]
before_tickets = {s["单号"] for s in quality.list_submissions()}
retry = quality.prepare_submissions([A, B, C])
reuse = {r["站点代码"]: r for r in retry["results"]}
check("重试时 A 沿用当轮有效单号（更正凭据）",
      reuse[A]["单号"] == corr_ticket and reuse[A]["处理"] == "沿用原单号")
check("A 原送达单号保留未重开", quality.find_submission(ticket[A])["status"] == "已送达")
check("重试时 B 沿用原单号", reuse[B]["单号"] == ticket[B] and reuse[B]["处理"] == "沿用原单号")
check("重试未新开任何凭据",
      {s["单号"] for s in quality.list_submissions()} == before_tickets)
retry_sub = quality.submit_submissions(station_codes=[A, B, C])
retry_map = {r["站点代码"]: r for r in retry_sub["results"]}
check("已送达的 A 不重复送审", retry_map[A]["处理"].startswith("已送审"))
check("C 另行送审成功", retry_map[C]["status"] == "待审核")
check("B 的渠道只收到一份通知", len(notices_of(B)) == 1)
check("A 原评分仅一条已发布记录",
      len([n for n in notices_of(A) if n["status"] == "已发布"]) == 1)

# 7. 值班员核对 A 原提醒的送达与接收资格 -------------------------------
deliv, msg = quality.check_deliverability(ticket[A])
check("A 渠道未确认时原提醒仍可送达", deliv["可送达"] is True, msg)
recip, msg = quality.verify_recipient(ticket[A])
check("A58 具备接收资格", recip["具备接收资格"] is True, msg)
entry, msg = notification.confirm_receipt(notice_a["id"])
check("A 的渠道接收确认办结", entry is not None and entry["接收确认"] == "已确认", msg)
deliv, msg = quality.check_deliverability(ticket[A])
check("办结后原提醒不再待送达", deliv["可送达"] is False, msg)

# 8. 单独关闭 C ---------------------------------------------------------
closed, msg = quality.close_submission(ticket[C], "站点整改已完成")
check("C 凭据单独关闭", closed["status"] == "已关闭", msg)
check("C 的待审核提醒一并撤销", notices_of(C)[0]["status"] == "已撤销")
deliv, msg = quality.check_deliverability(ticket[C])
check("已关闭凭据不可送达", deliv["可送达"] is False)

# 9. 汇总：已送达、等审核、已关闭分开统计，与预警发布一致 ---------------
summary = quality.submission_summary()
check("已送达站数=2（A58、B）", summary["已送达"] == 2, str(summary))
check("等审核站数=1（A65 更正）", summary["等审核"] == 1, str(summary))
check("已关闭站数=1（C）", summary["已关闭"] == 1, str(summary))
check("待送审站数=0", summary["待送审"] == 0, str(summary))
check("汇总与预警发布保持一致", summary["与预警发布一致"] is True,
      ",".join(summary["不一致项"]))

# 10. 质量扫描不再重复开预警 --------------------------------------------
before = len(store.rows("notification"))
first = quality.batch_evaluate_and_alert()
second = quality.batch_evaluate_and_alert()
check("在办站点不重复触发预警", first["triggered_alerts"] == 0
      and second["triggered_alerts"] == 0,
      f"first={first['triggered_alerts']}, second={second['triggered_alerts']}")
check("扫描未新增重复预警记录", len(store.rows("notification")) == before)

print()
if FAILED:
    print(f"共 {len(FAILED)} 项未通过：")
    for item in FAILED:
        print(f"  - {item}")
    sys.exit(1)
print("全部验证通过")
