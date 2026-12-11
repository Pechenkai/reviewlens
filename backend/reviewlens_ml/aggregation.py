from statistics import mean
from time import perf_counter

from .schemas import (
    AnalysisSummary,
    Complaint,
    ComplaintGroup,
    IssueEvidence,
    IssueResult,
    ReviewInput,
)


def aggregate(
    reviews: list[ReviewInput],
    groups: list[ComplaintGroup],
    complaints: dict[str, Complaint],
    *,
    started: float,
) -> tuple[list[IssueResult], AnalysisSummary]:
    total = len(reviews)
    all_ratings = [review.rating for review in reviews if review.rating is not None]
    all_affected = set()
    issues = []
    review_order = {review.id: i for i, review in enumerate(reviews)}
    for group in groups:
        quotes: dict[str, dict[str, None]] = {}
        for complaint_id in group.complaint_ids:
            complaint = complaints[complaint_id]
            quotes.setdefault(complaint.review_id, {})[complaint.evidence] = None
        supporting = [
            reviews[review_order[key]]
            for key in sorted(quotes, key=review_order.__getitem__)
        ]
        evidence = [
            IssueEvidence(review=review, evidence=list(quotes[review.id]))
            for review in supporting
        ]
        ratings = [review.rating for review in supporting if review.rating is not None]
        count = len(evidence)
        all_affected.update(quotes)
        priority = "low"
        if count * 100 >= 15 * total:
            priority = "high"
        elif count * 100 >= 5 * total:
            priority = "medium"
        issues.append(
            IssueResult(
                group=group,
                reviews=evidence,
                review_count=count,
                review_share=count / total,
                average_rating=mean(ratings) if ratings else None,
                priority=priority,
            )
        )
    issues.sort(key=lambda issue: (-issue.review_count, issue.group.id))
    return issues, AnalysisSummary(
        total_reviews=total,
        negative_reviews=sum(rating <= 2 for rating in all_ratings)
        if all_ratings
        else None,
        reviews_with_issues=len(all_affected),
        average_rating=mean(all_ratings) if all_ratings else None,
        total_issues=len(issues),
        duration_seconds=perf_counter() - started,
    )
