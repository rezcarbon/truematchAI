"""Compute daily learning metrics from assessments and outcomes.

Calculates precision, recall, F1-score, and confidence calibration
by comparing predicted outcomes (capability_score >= threshold) against
actual hiring decisions (HiringOutcome.hiring_decision).
"""
from __future__ import annotations

import logging
from datetime import date, datetime, timedelta

from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import utcnow
from app.models.assessment import Assessment, AssessmentStatus, DecisionType
from app.models.hiring_outcome import HiringDecision, HiringOutcome
from app.models.learning_metrics import AssessmentMetrics
from app.models.position import Position
from app.models.winner_family_assessment import WinnerFamilyAssessment

logger = logging.getLogger("truematch.metrics_collector")

HIRE_THRESHOLD = 60  # capability_score >= this means "hire prediction"


class MetricsCollector:
    """Calculates daily precision, recall, F1 from assessment predictions vs actual outcomes."""

    def __init__(self, db: AsyncSession):
        self.db = db

    async def calculate_daily_metrics(
        self, metric_date: date, model_version: str = "v1"
    ) -> AssessmentMetrics:
        """
        Compute metrics for all assessments completed on metric_date.

        Comparison logic:
        - Predicted "hire" if capability_score >= HIRE_THRESHOLD (60)
        - Actual "hire" if HiringOutcome.hiring_decision == hired

        Args:
            metric_date: Date to calculate metrics for
            model_version: Model version tag (v1, v2, etc.)

        Returns:
            AssessmentMetrics object with computed values

        Raises:
            Exception: Database errors are logged but not raised
                      (metrics must never block operations)
        """
        try:
            logger.info(f"Computing metrics for {metric_date} (model {model_version})")

            # Get all assessments completed on metric_date using date range
            # (func.date() comparison doesn't work reliably with SQLAlchemy, so use range query)
            metric_start = datetime.combine(metric_date, datetime.min.time())
            metric_end = metric_start + timedelta(days=1)

            stmt = select(Assessment).where(
                and_(
                    Assessment.updated_at >= metric_start,
                    Assessment.updated_at < metric_end,
                    Assessment.status == AssessmentStatus.completed,
                    Assessment.capability_score.isnot(None),
                )
            )
            result = await self.db.execute(stmt)
            assessments = result.scalars().all()

            tp, tn, fp, fn = 0, 0, 0, 0
            confidences: list[float] = []

            # For each assessment, check if outcome was recorded
            for assessment in assessments:
                # Get hiring outcome for this assessment
                outcome_stmt = select(HiringOutcome).where(
                    and_(
                        HiringOutcome.position_id == assessment.position_id,
                        HiringOutcome.candidate_id == assessment.user_id,
                    )
                ).order_by(HiringOutcome.created_at.desc()).limit(1)

                outcome_result = await self.db.execute(outcome_stmt)
                outcome = outcome_result.scalar_one_or_none()

                if outcome:
                    # Prediction: score >= HIRE_THRESHOLD means "hire recommendation"
                    predicted_hire = (assessment.capability_score or 0) >= HIRE_THRESHOLD
                    # Actual: hired if decision is hired or offer_declined is also positive
                    actual_hire = outcome.hiring_decision in (
                        HiringDecision.hired,
                        HiringDecision.offer_declined,  # they got the job
                    )

                    # Update confusion matrix
                    if predicted_hire and actual_hire:
                        tp += 1
                    elif not predicted_hire and not actual_hire:
                        tn += 1
                    elif predicted_hire and not actual_hire:
                        fp += 1
                    else:  # not predicted_hire and actual_hire
                        fn += 1

                    # Extract confidence from decision_type
                    confidence = self._decision_type_to_confidence(
                        assessment.decision_type or DecisionType.escalate
                    )
                    confidences.append(confidence)

            # Compute metrics
            total = tp + tn + fp + fn

            if total > 0:
                accuracy = (tp + tn) / total
                precision = tp / (tp + fp) if (tp + fp) > 0 else 0.0
                recall = tp / (tp + fn) if (tp + fn) > 0 else 0.0
                if precision + recall > 0:
                    f1 = 2 * precision * recall / (precision + recall)
                else:
                    f1 = 0.0
                fpr = fp / (fp + tn) if (fp + tn) > 0 else 0.0
                fnr = fn / (fn + tp) if (fn + tp) > 0 else 0.0
                avg_confidence = sum(confidences) / len(confidences) if confidences else 0.5
                ece = abs(avg_confidence - accuracy)
            else:
                accuracy = None
                precision = None
                recall = None
                f1 = None
                fpr = None
                fnr = None
                avg_confidence = None
                ece = None

            # Create metrics record
            metrics = AssessmentMetrics(
                metric_date=metric_date,
                model_version=model_version,
                total_assessments=len(assessments),
                assessments_with_outcome=total,
                true_positives=tp,
                true_negatives=tn,
                false_positives=fp,
                false_negatives=fn,
                accuracy=round(accuracy, 4) if accuracy is not None else None,
                precision=round(precision, 4) if precision is not None else None,
                recall=round(recall, 4) if recall is not None else None,
                f1_score=round(f1, 4) if f1 is not None else None,
                false_positive_rate=round(fpr, 4) if fpr is not None else None,
                false_negative_rate=round(fnr, 4) if fnr is not None else None,
                avg_confidence=round(avg_confidence, 4) if avg_confidence is not None else None,
                expected_calibration_error=round(ece, 4) if ece is not None else None,
                metrics_by_role={},  # Populated below
                thresholds_tested={},  # Populated below
                created_at=utcnow(),
                updated_at=utcnow(),
            )

            # Compute per-role metrics
            metrics.metrics_by_role = await self._compute_role_metrics(
                assessments, metric_date
            )

            self.db.add(metrics)
            await self.db.flush()

            if total > 0:
                logger.info(
                    f"Metrics for {metric_date}: Accuracy={accuracy:.1%}, "
                    f"Precision={precision:.1%}, Recall={recall:.1%}, "
                    f"F1={f1:.1%}, ECE={ece:.4f}, Total={len(assessments)}"
                )
            else:
                logger.info(
                    f"Metrics for {metric_date}: No outcomes recorded, Total assessments={len(assessments)}"
                )

            return metrics

        except Exception as exc:
            logger.error(f"Failed to compute metrics for {metric_date}: {exc}", exc_info=True)
            # Don't raise — metrics must not block operations
            # Return empty metrics record
            return AssessmentMetrics(
                metric_date=metric_date,
                model_version=model_version,
                total_assessments=0,
                assessments_with_outcome=0,
                true_positives=0,
                true_negatives=0,
                false_positives=0,
                false_negatives=0,
                accuracy=None,
                precision=None,
                recall=None,
                f1_score=None,
                false_positive_rate=None,
                false_negative_rate=None,
                avg_confidence=None,
                expected_calibration_error=None,
                created_at=utcnow(),
                updated_at=utcnow(),
            )

    async def _compute_role_metrics(
        self, assessments: list[Assessment], metric_date: date
    ) -> dict:
        """Compute metrics per role."""
        by_role: dict[str, dict] = {}

        for assessment in assessments:
            # Get position to extract role
            position = await self.db.get(Position, assessment.position_id)
            if not position:
                continue

            role = position.title or "unknown"
            if role not in by_role:
                by_role[role] = {"tp": 0, "tn": 0, "fp": 0, "fn": 0}

            # Get outcome
            outcome_stmt = select(HiringOutcome).where(
                HiringOutcome.position_id == assessment.position_id
            ).order_by(HiringOutcome.created_at.desc()).limit(1)

            outcome_result = await self.db.execute(outcome_stmt)
            outcome = outcome_result.scalar_one_or_none()

            if outcome:
                predicted_hire = (assessment.capability_score or 0) >= HIRE_THRESHOLD
                actual_hire = outcome.hiring_decision in (
                    HiringDecision.hired,
                    HiringDecision.offer_declined,
                )

                if predicted_hire and actual_hire:
                    by_role[role]["tp"] += 1
                elif not predicted_hire and not actual_hire:
                    by_role[role]["tn"] += 1
                elif predicted_hire and not actual_hire:
                    by_role[role]["fp"] += 1
                else:
                    by_role[role]["fn"] += 1

        # Compute metrics per role
        role_metrics = {}
        for role, cm in by_role.items():
            tp, tn, fp, fn = cm["tp"], cm["tn"], cm["fp"], cm["fn"]
            total = tp + tn + fp + fn

            if total > 0:
                accuracy = (tp + tn) / total
                precision = tp / (tp + fp) if (tp + fp) > 0 else 0.0
                recall = tp / (tp + fn) if (tp + fn) > 0 else 0.0
                f1 = (
                    2 * precision * recall / (precision + recall)
                    if (precision + recall) > 0
                    else 0.0
                )

                role_metrics[role] = {
                    "accuracy": round(accuracy, 4),
                    "precision": round(precision, 4),
                    "recall": round(recall, 4),
                    "f1": round(f1, 4),
                    "sample_size": total,
                    "tp": tp,
                    "tn": tn,
                    "fp": fp,
                    "fn": fn,
                }

        return role_metrics

    async def compute_family_predictiveness(self) -> dict:
        """Compute predictiveness per family by joining assessments to outcomes.

        STEP 2 - Outcome Calibration: For each family (delivered_outcomes, trajectory,
        ownership_under_adversity, learning_velocity, consistency), compute:
        - hired_mean: average score for candidates who were hired
        - not_hired_mean: average score for candidates not hired
        - delta: difference (predictiveness indicator)
        - sample_size: number of outcomes with recorded assessment

        Returns dict keyed by family name with {hired_mean, not_hired_mean, delta, samples}.
        """
        predictiveness = {}

        # Query all recorded assessments joined with their outcomes
        stmt = (
            select(WinnerFamilyAssessment, HiringOutcome)
            .join(
                HiringOutcome,
                and_(
                    WinnerFamilyAssessment.candidate_id == HiringOutcome.candidate_id,
                    # Optional position_id match if both present
                ),
            )
            .where(HiringOutcome.hiring_decision.in_([HiringDecision.hired, HiringDecision.not_hired]))
        )

        result = await self.db.execute(stmt)
        pairs = result.all()

        # Accumulate scores by family and hiring decision
        family_scores = {
            "delivered_outcomes": {"hired": [], "not_hired": []},
            "trajectory": {"hired": [], "not_hired": []},
            "ownership_under_adversity": {"hired": [], "not_hired": []},
            "learning_velocity": {"hired": [], "not_hired": []},
            "consistency": {"hired": [], "not_hired": []},
        }

        for assessment, outcome in pairs:
            hired = outcome.hiring_decision == HiringDecision.hired
            outcome_key = "hired" if hired else "not_hired"

            if assessment.delivered_outcomes_score is not None:
                family_scores["delivered_outcomes"][outcome_key].append(assessment.delivered_outcomes_score)
            if assessment.trajectory_score is not None:
                family_scores["trajectory"][outcome_key].append(assessment.trajectory_score)
            if assessment.ownership_under_adversity_score is not None:
                family_scores["ownership_under_adversity"][outcome_key].append(assessment.ownership_under_adversity_score)
            if assessment.learning_velocity_score is not None:
                family_scores["learning_velocity"][outcome_key].append(assessment.learning_velocity_score)
            if assessment.consistency_score is not None:
                family_scores["consistency"][outcome_key].append(assessment.consistency_score)

        # Compute means and deltas
        for family, scores_dict in family_scores.items():
            hired_scores = scores_dict["hired"]
            not_hired_scores = scores_dict["not_hired"]

            hired_mean = sum(hired_scores) / len(hired_scores) if hired_scores else None
            not_hired_mean = sum(not_hired_scores) / len(not_hired_scores) if not_hired_scores else None

            # Delta is the difference (positive = higher score correlates with hire)
            delta = None
            if hired_mean is not None and not_hired_mean is not None:
                delta = hired_mean - not_hired_mean

            predictiveness[family] = {
                "hired_mean": hired_mean,
                "not_hired_mean": not_hired_mean,
                "delta": delta,
                "sample_size": len(hired_scores) + len(not_hired_scores),
                "hired_count": len(hired_scores),
                "not_hired_count": len(not_hired_scores),
            }

        return predictiveness

    def _decision_type_to_confidence(self, decision_type: DecisionType) -> float:
        """Map decision_type to confidence score (0.0-1.0)."""
        mapping = {
            DecisionType.approval: 0.9,  # Very confident
            DecisionType.advisory: 0.7,  # Moderately confident
            DecisionType.escalate: 0.4,  # Uncertain
        }
        return mapping.get(decision_type, 0.5)


__all__ = ["MetricsCollector", "HIRE_THRESHOLD"]
