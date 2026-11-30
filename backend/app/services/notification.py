"""预警发布领域服务：多渠道分发、质量联动与航线预警通知。"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from app.services.base import BaseModuleService
from app.store import store


class NotificationService(BaseModuleService):
    MODULE = "notification"
    ENTITY = "发布记录"
    OPERATION_TERM = "审核发布"
    LIST_FIELDS = ["预警内容", "发布范围", "发布渠道", "发布时间", "接收确认", "撤销条件", "发布状态", "备注说明"]
    REQUIRED_FIELDS = ["预警内容", "发布范围", "发布渠道"]
    STATUS_ORDER = ["草稿", "待审核", "已发布", "已撤销"]
    ACTION_RULES = {"审核发布": "已发布", "追加接收": "草稿", "撤销发布": "已撤销"}
    NEGATIVE_ACTIONS = ["撤销发布"]

    def run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        """核准质量送审提醒前，先按分站送审凭据校验站点、评估轮次和收件方。"""
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        if action == "审核发布" and entry.get("送审单号"):
            from app.services import SERVICES
            quality_svc = SERVICES["quality"]
            ok, message = quality_svc.validate_submission_for_publish(entry)
            if not ok:
                return None, message
            entry, message = super().run_action(entry_id, action)
            entry["发布状态"] = entry["status"]
            quality_svc.mark_submission_delivered(entry["送审单号"])
            return entry, message
        return super().run_action(entry_id, action)

    def create_submission_notice(self, submission: dict[str, Any]) -> dict[str, Any]:
        """按送审凭据生成待审核的整改/更正提醒，收件方为凭据登记的气象中心。"""
        score = submission["评分"]
        station = submission["站点代码"]
        if submission["提醒类型"] == "评分更正":
            content = f"站点{station}质量评分更正为{score}分，请气象中心复核"
            if score < 60:
                content += "，仍需整改"
            revoke_cond = "更正复核完成后撤销"
        else:
            content = f"站点{station}数据质量低分提醒（{score}分），请气象中心审核整改"
            revoke_cond = "质量回升至60分以上"
        rows = store.rows(self.MODULE)
        next_id = max((int(r.get("id", 0)) for r in rows), default=0) + 1
        entry = {
            "id": next_id,
            "预警内容": content,
            "发布范围": submission["收件方"],
            "发布渠道": "系统通知",
            "发布时间": datetime.now().strftime("%Y-%m-%d %H:%M"),
            "接收确认": "待确认",
            "撤销条件": revoke_cond,
            "发布状态": "待审核",
            "备注说明": f"送审单号:{submission['单号']}",
            "送审单号": submission["单号"],
            "站点代码": station,
            "评估轮次": submission["评估轮次"],
            "评分": score,
            "status": "待审核",
            "pending": True,
            "abnormal": score < 60,
        }
        rows.append(entry)
        return entry

    def confirm_receipt(self, entry_id: int) -> tuple[dict[str, Any] | None, str]:
        """办结已发布预警的渠道接收确认。"""
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        if entry.get("status") != "已发布":
            return None, "仅已发布的预警可办结接收确认"
        if entry.get("接收确认") == "已确认":
            return entry, "接收确认此前已办结"
        entry["接收确认"] = "已确认"
        return entry, "接收确认已办结"

    def publish_by_channel(self, content: str, scope: str, channel: str, source: str = "") -> dict[str, Any]:
        """按渠道发布预警：系统通知、短信、邮件三种渠道。"""
        rows = store.rows(self.MODULE)
        next_id = max((int(r.get("id", 0)) for r in rows), default=0) + 1
        entry = {
            "id": next_id,
            "预警内容": content,
            "发布范围": scope,
            "发布渠道": channel,
            "发布时间": datetime.now().strftime("%Y-%m-%d %H:%M"),
            "接收确认": "已发布" if channel == "系统通知" else "待确认",
            "撤销条件": "条件解除后撤销",
            "发布状态": "已发布",
            "备注说明": source,
            "status": "已发布",
            "pending": False,
            "abnormal": False,
        }
        rows.append(entry)
        return entry

    def broadcast_to_channels(self, content: str, scope: str, channels: list[str] | None = None) -> dict[str, Any]:
        """向多个渠道同步广播同一条预警。返回各渠道发布结果。"""
        if channels is None:
            channels = ["系统通知", "短信", "邮件"]
        results = {}
        for ch in channels:
            entry = self.publish_by_channel(content, scope, ch, source="多播广播")
            results[ch] = {"id": entry["id"], "status": entry["status"]}
        return {"content": content, "channels": results}

    def generate_from_route_alert(self, route_alert_id: int) -> dict[str, Any] | None:
        """从航线预警生成发布通知。"""
        alert = store.find("route_alert", route_alert_id)
        if alert is None or alert.get("status") != "已发布":
            return None
        content = f"航线{alert.get('航线编号','')}发布{alert.get('预警等级','')}级预警：{alert.get('预警类型','')}，影响航段{alert.get('影响航段','')}"
        return self.publish_by_channel(
            content=content,
            scope="签派中心",
            channel="系统通知",
            source=f"航线预警联动(route_alert#{route_alert_id})"
        )

    def get_active_alerts(self) -> list[dict[str, Any]]:
        """返回当前所有已发布未撤销的活跃预警。"""
        return [
            r for r in store.rows(self.MODULE)
            if r.get("status") == "已发布"
        ]

    def revoke_by_source(self, source_pattern: str) -> int:
        """根据来源标注批量撤销相关预警。返回撤销数量。"""
        count = 0
        for r in store.rows(self.MODULE):
            if source_pattern in r.get("备注说明", "") and r.get("status") == "已发布":
                r["status"] = "已撤销"
                r["pending"] = False
                count += 1
        return count
