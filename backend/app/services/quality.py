"""质量评估领域服务：数据质量打分、异常关联与预警触发。"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from app.services.base import BaseModuleService
from app.store import store

# 送审凭据状态：待送审 → 待审核 → 已送达；任何环节都可单独关闭
SUBMISSION_STATUSES = ["待送审", "待审核", "已送达", "已关闭"]
# 低分预警阈值：低于该分数触发整改提醒
LOW_SCORE_THRESHOLD = 60.0
# 送审凭据状态与预警发布记录状态的对应关系，用于汇总一致性核对
NOTIFICATION_STATUS_MAP = {
    "待审核": {"待审核"},
    "已送达": {"已发布"},
    "已关闭": {"已撤销", "已发布"},  # 已送达后关闭的保留已发布记录供回查
}


class QualityService(BaseModuleService):
    MODULE = "quality"
    ENTITY = "评估记录"
    OPERATION_TERM = "签认评估"
    LIST_FIELDS = ["评估对象", "评估标准", "数据完整率", "异常次数", "评估得分", "评估人员", "评估状态", "备注说明"]
    REQUIRED_FIELDS = ["评估对象", "评估标准", "数据完整率"]
    STATUS_ORDER = ["草稿", "待签认", "已签认", "已整改"]
    ACTION_RULES = {"签认评估": "已签认", "申诉反馈": "待签认", "提交整改": "已整改"}
    NEGATIVE_ACTIONS = []

    def __init__(self) -> None:
        # 分站送审凭据登记簿：每个站点、每个评估轮次独立核算，
        # 凭据单号在断线重试时沿用，保证批量送审幂等。
        self._submissions: list[dict[str, Any]] = []
        self._submission_seq = 0

    # ------------------------------------------------------------------
    # 送审凭据基础操作
    # ------------------------------------------------------------------
    def current_round(self) -> str:
        """当前评估轮次（按月）。"""
        return datetime.now().strftime("%Y-%m")

    def _next_ticket_no(self, eval_round: str) -> str:
        self._submission_seq += 1
        return f"QS-{eval_round}-{self._submission_seq:04d}"

    def find_submission(self, ticket_no: str) -> dict[str, Any] | None:
        for item in self._submissions:
            if item["单号"] == ticket_no:
                return item
        return None

    def list_submissions(self, eval_round: str | None = None) -> list[dict[str, Any]]:
        return [
            dict(item) for item in self._submissions
            if eval_round is None or item["评估轮次"] == eval_round
        ]

    def _active_submission(
        self, station_code: str, eval_round: str
    ) -> dict[str, Any] | None:
        """站点当轮最新一张未关闭凭据（更正会另起新凭据，旧的留作历史）。"""
        candidates = [
            item for item in self._submissions
            if item["站点代码"] == station_code
            and item["评估轮次"] == eval_round
            and item["status"] != "已关闭"
        ]
        return candidates[-1] if candidates else None

    def _new_submission(
        self,
        station_code: str,
        eval_round: str,
        score: float,
        notice_type: str = "低分整改",
        corrected_from: str | None = None,
    ) -> dict[str, Any]:
        submission = {
            "单号": self._next_ticket_no(eval_round),
            "站点代码": station_code,
            "评估轮次": eval_round,
            "评分": score,
            "收件方": "气象中心",
            "提醒类型": notice_type,
            "status": "待送审",
            "notification_id": None,
            "更正自": corrected_from,
            "创建时间": datetime.now().strftime("%Y-%m-%d %H:%M"),
            "送达时间": None,
            "关闭原因": None,
        }
        self._submissions.append(submission)
        return submission

    # ------------------------------------------------------------------
    # 批量送审：多选站点一次提交，断线重试沿用单号，待送站可单独接续
    # ------------------------------------------------------------------
    def prepare_submissions(
        self, station_codes: list[str], eval_round: str | None = None
    ) -> dict[str, Any]:
        """为选中站点开具送审凭据。已有未关闭凭据的站沿用原单号，不重复开单。"""
        eval_round = eval_round or self.current_round()
        results = []
        for code in station_codes:
            existing = self._active_submission(code, eval_round)
            if existing is not None:
                results.append({"站点代码": code, "单号": existing["单号"],
                                "status": existing["status"], "处理": "沿用原单号"})
                continue
            evaluation = self.evaluate_station_quality(code)
            submission = self._new_submission(code, eval_round, evaluation["score"])
            results.append({"站点代码": code, "单号": submission["单号"],
                            "status": submission["status"], "处理": "新开具"})
        return {"评估轮次": eval_round, "results": results}

    def submit_submissions(
        self,
        station_codes: list[str] | None = None,
        ticket_nos: list[str] | None = None,
        eval_round: str | None = None,
    ) -> dict[str, Any]:
        """把待送审凭据的整改提醒交气象中心审核。

        每站独立办理：已送到的站沿用原单号不重复送，个别站失败不影响其他站，
        待送站之后可以单独接着办。
        """
        eval_round = eval_round or self.current_round()
        targets: list[dict[str, Any]] = []
        for ticket_no in ticket_nos or []:
            submission = self.find_submission(ticket_no)
            if submission is not None:
                targets.append(submission)
        for code in station_codes or []:
            submission = self._active_submission(code, eval_round)
            if submission is not None and submission not in targets:
                targets.append(submission)
        results = []
        for submission in targets:
            try:
                results.append(self._submit_one(submission))
            except Exception as exc:  # 单站失败不阻断批量
                results.append({"站点代码": submission["站点代码"], "单号": submission["单号"],
                                "status": submission["status"], "处理": f"送审失败：{exc}"})
        return {"评估轮次": eval_round, "results": results}

    def _submit_one(self, submission: dict[str, Any]) -> dict[str, Any]:
        base = {"站点代码": submission["站点代码"], "单号": submission["单号"]}
        if submission["status"] == "已关闭":
            return {**base, "status": submission["status"], "处理": "凭据已关闭，跳过"}
        if submission["status"] != "待送审":
            return {**base, "status": submission["status"],
                    "处理": "已送审，沿用原单号",
                    "notification_id": submission["notification_id"]}
        from app.services import SERVICES
        notif_svc = SERVICES["notification"]
        notice = notif_svc.create_submission_notice(submission)
        submission["notification_id"] = notice["id"]
        submission["status"] = "待审核"
        return {**base, "status": submission["status"],
                "处理": "已送气象中心审核", "notification_id": notice["id"]}

    # ------------------------------------------------------------------
    # 评分更正：与渠道确认冲突时保留原记录，另起更正凭据
    # ------------------------------------------------------------------
    def correct_score(
        self, station_code: str, new_score: float, eval_round: str | None = None
    ) -> tuple[dict[str, Any] | None, str]:
        """评分负责人提交更正评分。

        - 凭据还未送审：直接更新当轮评分；
        - 提醒待审核：撤回原送审后按新评分重新送审；
        - 提醒已发布（尤其渠道确认未办结，与原送审冲突）：原记录保留原评分和
          当时的接收范围供回查，另起更正凭据送出；只动本站凭据，不影响其他站。
        """
        eval_round = eval_round or self.current_round()
        submission = self._active_submission(station_code, eval_round)
        if submission is None:
            return None, f"站点{station_code}在{eval_round}轮次没有可更正的送审凭据"
        old_score = submission["评分"]
        notice = (
            store.find("notification", submission["notification_id"])
            if submission["notification_id"] is not None else None
        )
        conflict = bool(
            notice and notice.get("status") == "已发布" and notice.get("接收确认") != "已确认"
        )
        if notice is None:
            submission["评分"] = new_score
            return {
                "冲突": False, "处理": "凭据未送审，已更新当轮评分",
                "原评分": old_score, "更正评分": new_score,
                "更正凭据": self._view(submission),
            }, "更正完成"
        if notice.get("status") == "待审核":
            notice["status"] = "已撤销"
            notice["发布状态"] = "已撤销"
            notice["pending"] = False
            submission["status"] = "已关闭"
            submission["关闭原因"] = f"评分更正为{new_score}分，原送审撤回"
            correction = self._new_submission(
                station_code, eval_round, new_score,
                notice_type="评分更正", corrected_from=submission["单号"],
            )
            self._submit_one(correction)
            return {
                "冲突": False, "处理": "原送审已撤回，按更正评分重新送审",
                "原评分": old_score, "更正评分": new_score,
                "原凭据": self._view(submission), "更正凭据": self._view(correction),
            }, "更正完成"
        # 已发布：保留原记录，另起更正凭据送出
        correction = self._new_submission(
            station_code, eval_round, new_score,
            notice_type="评分更正", corrected_from=submission["单号"],
        )
        self._submit_one(correction)
        message = "更正完成"
        if conflict:
            message = "原提醒渠道确认未办结，与更正冲突：原记录保留，更正已另行送出"
        return {
            "冲突": conflict, "处理": "原发布记录保留原评分与接收范围，更正凭据另行送出",
            "原评分": old_score, "更正评分": new_score,
            "原凭据": self._view(submission), "更正凭据": self._view(correction),
        }, message

    # ------------------------------------------------------------------
    # 送达核实、接收资格与单独关闭
    # ------------------------------------------------------------------
    def check_deliverability(self, ticket_no: str) -> tuple[dict[str, Any] | None, str]:
        """值班员从评估页核实原提醒是否还可送达。"""
        submission = self.find_submission(ticket_no)
        if submission is None:
            return None, f"送审凭据 {ticket_no} 不存在"
        notice = (
            store.find("notification", submission["notification_id"])
            if submission["notification_id"] is not None else None
        )
        if submission["status"] == "已关闭":
            return {"可送达": False, "须单独关闭": False,
                    "凭据": self._view(submission)}, "凭据已关闭"
        if notice is None:
            return {"可送达": False, "须单独关闭": False,
                    "凭据": self._view(submission)}, "尚未送审，无可送达提醒"
        if notice.get("status") == "已发布" and notice.get("接收确认") != "已确认":
            return {"可送达": True, "须单独关闭": False,
                    "凭据": self._view(submission),
                    "notification_id": notice["id"]}, "原提醒仍可送达，等待渠道确认"
        if notice.get("status") == "已发布":
            return {"可送达": False, "须单独关闭": False,
                    "凭据": self._view(submission),
                    "notification_id": notice["id"]}, "渠道接收确认已办结"
        return {"可送达": False, "须单独关闭": True,
                "凭据": self._view(submission),
                "notification_id": notice["id"]}, "原提醒已不可送达，须单独关闭"

    def verify_recipient(self, ticket_no: str) -> tuple[dict[str, Any] | None, str]:
        """核对凭据登记收件方与发布记录接收范围，确认接收资格。"""
        submission = self.find_submission(ticket_no)
        if submission is None:
            return None, f"送审凭据 {ticket_no} 不存在"
        notice = (
            store.find("notification", submission["notification_id"])
            if submission["notification_id"] is not None else None
        )
        if notice is None:
            return None, "凭据尚未送审，无接收记录可核对"
        scope_match = notice.get("发布范围") == submission["收件方"]
        state_ok = notice.get("status") in ("待审核", "已发布") and submission["status"] != "已关闭"
        eligible = scope_match and state_ok
        return {
            "具备接收资格": eligible,
            "登记收件方": submission["收件方"],
            "发布范围": notice.get("发布范围"),
            "发布状态": notice.get("status"),
            "接收确认": notice.get("接收确认"),
            "凭据": self._view(submission),
        }, "接收资格有效" if eligible else "接收资格不成立"

    def close_submission(
        self, ticket_no: str, reason: str = ""
    ) -> tuple[dict[str, Any] | None, str]:
        """单独关闭一张凭据；待审核的提醒一并撤销，已发布的保留供回查。"""
        submission = self.find_submission(ticket_no)
        if submission is None:
            return None, f"送审凭据 {ticket_no} 不存在"
        if submission["status"] == "已关闭":
            return self._view(submission), "凭据已是关闭状态"
        notice = (
            store.find("notification", submission["notification_id"])
            if submission["notification_id"] is not None else None
        )
        if notice is not None and notice.get("status") == "待审核":
            notice["status"] = "已撤销"
            notice["发布状态"] = "已撤销"
            notice["pending"] = False
        submission["status"] = "已关闭"
        submission["关闭原因"] = reason or "值班员单独关闭"
        return self._view(submission), "凭据已单独关闭"

    # ------------------------------------------------------------------
    # 与预警发布联动：核准校验与送达登记
    # ------------------------------------------------------------------
    def validate_submission_for_publish(
        self, notice: dict[str, Any]
    ) -> tuple[bool, str]:
        """预警发布核准送审提醒前，按凭据校验站点、评估轮次和收件方。"""
        ticket_no = notice.get("送审单号")
        submission = self.find_submission(ticket_no) if ticket_no else None
        if submission is None:
            return False, f"送审凭据 {ticket_no or '（缺失）'} 不存在，禁止核准"
        if submission["status"] == "已关闭":
            return False, f"凭据 {ticket_no} 已关闭，禁止核准"
        if submission["status"] == "已送达":
            return False, f"凭据 {ticket_no} 已送达，请勿重复核准"
        if notice.get("站点代码") != submission["站点代码"]:
            return False, "发布记录站点与送审凭据不一致"
        if notice.get("评估轮次") != submission["评估轮次"]:
            return False, "发布记录评估轮次与送审凭据不一致"
        if notice.get("发布范围") != submission["收件方"]:
            return False, "发布范围与凭据登记收件方不一致"
        return True, "校验通过"

    def mark_submission_delivered(self, ticket_no: str) -> None:
        submission = self.find_submission(ticket_no)
        if submission is not None and submission["status"] == "待审核":
            submission["status"] = "已送达"
            submission["送达时间"] = datetime.now().strftime("%Y-%m-%d %H:%M")

    # ------------------------------------------------------------------
    # 汇总：已送达、等审核、已关闭分开统计，并与预警发布保持一致
    # ------------------------------------------------------------------
    def submission_summary(self, eval_round: str | None = None) -> dict[str, Any]:
        eval_round = eval_round or self.current_round()
        submissions = [
            item for item in self._submissions if item["评估轮次"] == eval_round
        ]
        counts = {status: 0 for status in SUBMISSION_STATUSES}
        for item in submissions:
            counts[item["status"]] += 1
        mismatches: list[str] = []
        for item in submissions:
            notice = (
                store.find("notification", item["notification_id"])
                if item["notification_id"] is not None else None
            )
            if item["status"] == "待送审":
                if notice is not None:
                    mismatches.append(f"{item['单号']} 待送审却已关联发布记录")
                continue
            if notice is None:
                mismatches.append(f"{item['单号']} 缺少关联发布记录")
                continue
            expected = NOTIFICATION_STATUS_MAP.get(item["status"], set())
            if notice.get("status") not in expected:
                mismatches.append(
                    f"{item['单号']} 凭据状态{item['status']}与发布记录{notice.get('status')}不一致"
                )
        return {
            "评估轮次": eval_round,
            "待送审": counts["待送审"],
            "等审核": counts["待审核"],
            "已送达": counts["已送达"],
            "已关闭": counts["已关闭"],
            "与预警发布一致": not mismatches,
            "不一致项": mismatches,
        }

    def _view(self, submission: dict[str, Any]) -> dict[str, Any]:
        return dict(submission)

    # ------------------------------------------------------------------
    # 低分站点扫描：供值班员多选送审
    # ------------------------------------------------------------------
    def low_score_stations(
        self,
        line: str | None = None,
        threshold: float = LOW_SCORE_THRESHOLD,
        eval_round: str | None = None,
    ) -> list[dict[str, Any]]:
        """扫描低分站点并带上当轮送审凭据状态，可按线路（如北线）过滤。"""
        eval_round = eval_round or self.current_round()
        station_meta = {r.get("站点代码"): r for r in store.rows("station")}
        items = []
        for entry in self.generate_quality_report():
            if entry["score"] >= threshold:
                continue
            meta = station_meta.get(entry["station_code"], {})
            region = meta.get("所属区域", "")
            if "北" in region:
                station_line = "北线"
            elif "南" in region:
                station_line = "南线"
            else:
                station_line = "其他"
            if line and station_line != line:
                continue
            submission = self._active_submission(entry["station_code"], eval_round)
            items.append({
                "station_code": entry["station_code"],
                "station_name": meta.get("站点名称", ""),
                "region": region,
                "line": station_line,
                "score": entry["score"],
                "level": entry["level"],
                "ticket_no": submission["单号"] if submission else None,
                "submission_status": submission["status"] if submission else "未送审",
            })
        return items

    # ------------------------------------------------------------------
    # 原有评分与自动预警逻辑
    # ------------------------------------------------------------------
    def evaluate_station_quality(
        self, station_code: str, anomalies: list[dict[str, Any]] | None = None
    ) -> dict[str, Any]:
        """对单个站点的数据质量做多维度评分（0-100）。"""
        observations = [
            r for r in store.rows("observation")
            if r.get("观测站点") == station_code
        ]
        total_obs = len(observations)
        if total_obs == 0:
            return {"station_code": station_code, "score": 100, "completeness": 100,
                    "anomaly_rate": 0, "anomaly_count": 0, "total_records": 0,
                    "level": "优", "details": "无观测记录"}
        # 完整率：检查每条观测的必填字段（气温、气压、能见度）非空
        complete = sum(
            1 for o in observations
            if o.get("气温") and o.get("气压") and o.get("能见度")
        )
        completeness = round(complete / total_obs * 100, 1)
        # 异常率：从传入的异常清单匹配
        if anomalies is None:
            from app.services.observation import ObservationService
            obs_svc = ObservationService()
            anomaly_list = obs_svc.scan_all_anomalies()
            station_anomalies = [
                a for a in anomaly_list
                if any(o["观测站点"] == station_code for o in observations if o["id"] == a.get("entry_id"))
            ]
        else:
            station_anomalies = anomalies
        anomaly_count = len(station_anomalies)
        anomaly_rate = round(anomaly_count / max(total_obs, 1) * 100, 1)
        # 综合得分：完整率*0.5 + (100-异常率)*0.5
        score = round(completeness * 0.5 + max(0, 100 - anomaly_rate) * 0.5, 1)
        if score >= 90:
            level = "优"
        elif score >= 75:
            level = "良"
        elif score >= 60:
            level = "中"
        else:
            level = "差"
        return {
            "station_code": station_code,
            "score": score,
            "completeness": completeness,
            "anomaly_rate": anomaly_rate,
            "anomaly_count": anomaly_count,
            "total_records": total_obs,
            "level": level,
        }

    def generate_quality_report(self) -> list[dict[str, Any]]:
        """生成全站点质量报告，按得分从低到高排列。"""
        stations = [r.get("站点代码", "") for r in store.rows("station")]
        report = [self.evaluate_station_quality(code) for code in stations if code]
        report.sort(key=lambda x: x["score"])
        return report

    def trigger_quality_alert(
        self, station_code: str, score: float, level: str
    ) -> dict[str, Any] | None:
        """当质量评分低于60分时，触发质量预警记录到预警发布模块。

        同一站点同一评估轮次已有待审核或已发布的提醒时直接复用，
        避免重复扫描开出重复预警。
        """
        if score >= LOW_SCORE_THRESHOLD:
            return None
        eval_round = self.current_round()
        marker = f"站点={station_code},轮次={eval_round}"
        for row in store.rows("notification"):
            if marker in row.get("备注说明", "") and row.get("status") in ("待审核", "已发布"):
                return None
        # 该站当轮已有送审凭据（含待送、在办、已关闭），不再重复开预警
        if any(
            item["站点代码"] == station_code and item["评估轮次"] == eval_round
            for item in self._submissions
        ):
            return None
        notif_rows = store.rows("notification")
        next_id = max((int(r.get("id", 0)) for r in notif_rows), default=0) + 1
        alert = {
            "id": next_id,
            "预警内容": f"站点{station_code}数据质量评为'{level}'（{score}分），建议人工核查",
            "发布范围": "气象中心",
            "发布渠道": "系统通知",
            "发布时间": datetime.now().strftime("%Y-%m-%d %H:%M"),
            "接收确认": "待确认",
            "撤销条件": "质量回升至60分以上",
            "发布状态": "待审核",
            "备注说明": f"来源:质量评估自动触发,{marker},得分={score}",
            "status": "待审核",
            "pending": True,
            "abnormal": True,
        }
        notif_rows.append(alert)
        return alert

    def batch_evaluate_and_alert(self) -> dict[str, Any]:
        """批量评估全部站点质量，对不合格的自动触发预警。返回统计。"""
        report = self.generate_quality_report()
        triggered = 0
        for item in report:
            result = self.trigger_quality_alert(item["station_code"], item["score"], item["level"])
            if result:
                triggered += 1
        # 同时创建一条评估汇总记录
        next_id = max((int(r.get("id", 0)) for r in store.rows(self.MODULE)), default=0) + 1
        summary = {
            "id": next_id,
            "评估对象": "全站点质量评估",
            "评估标准": "数据完整率+异常率综合评分",
            "数据完整率": str(round(sum(r["completeness"] for r in report) / max(len(report), 1), 1)),
            "异常次数": str(sum(r["anomaly_count"] for r in report)),
            "评估得分": str(round(sum(r["score"] for r in report) / max(len(report), 1), 1)),
            "评估人员": "自动评估系统",
            "评估状态": "已签认",
            "备注说明": f"自动触发预警{triggered}条",
            "status": "已签认",
            "pending": False,
            "abnormal": triggered > 0,
        }
        store.rows(self.MODULE).append(summary)
        return {"total_stations": len(report), "triggered_alerts": triggered, "report": report}
