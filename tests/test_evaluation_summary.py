from ersim.evaluation.summary import paired_comparison, summarize


def day(algorithm, seed, harm, *, mode="online", status="ok", patients=10):
    return {"scenario": "normal", "algorithm": algorithm, "seed": seed, "mode": mode,
            "status": status, "mean_harm": harm, "patient_count": patients,
            "total_harm": harm * patients if harm is not None else None}


def test_pairs_use_whole_days_and_negative_difference_favors_candidate():
    pairs = [(8, 10), (16, 20)]
    comparison = paired_comparison(pairs, samples=100, seed=3)
    assert comparison["mean_harm_difference"] == -3
    assert comparison["harm_reduction_percent"] == 20
    assert comparison["day_win_rate"] == 1
    assert comparison["difference_ci_low"] <= -3 <= comparison["difference_ci_high"]
    assert paired_comparison(pairs, samples=100, seed=3) == comparison


def test_no_interval_for_single_day_and_no_percent_for_zero_baseline():
    comparison = paired_comparison([(1, 0)])
    assert comparison["mean_harm_difference"] == 1
    assert comparison["difference_ci_low"] is None
    assert comparison["harm_reduction_percent"] is None


def test_summary_gives_days_equal_weight_and_matches_by_seed():
    rows = summarize([day("baseline", 1, 10), day("A", 2, 20, patients=100),
                      day("baseline", 2, 30), day("A", 1, 0, patients=1)], baseline="baseline")
    candidate = next(r for r in rows if r["algorithm"] == "A")
    assert candidate["mean_harm"] == 10
    assert candidate["mean_harm_difference"] == -10
    assert candidate["harm_reduction_percent"] == 50
    assert candidate["rank"] == 1


def test_failed_candidate_is_unranked_and_cannot_win_using_successful_subset():
    rows = summarize([day("baseline", 1, 10), day("baseline", 2, 10),
                      day("A", 1, 0), day("A", 2, None, status="failed")], baseline="baseline")
    candidate = next(r for r in rows if r["algorithm"] == "A")
    assert candidate["failed_runs"] == 1
    assert candidate["rank"] is None
    assert candidate["mean_harm"] is None
    assert candidate["mean_harm_difference"] is None


def test_failed_baseline_suppresses_partial_improvement():
    rows = summarize([day("baseline", 1, 10), day("baseline", 2, None, status="failed"),
                      day("A", 1, 0), day("A", 2, 0)], baseline="baseline")
    candidate = next(r for r in rows if r["algorithm"] == "A")
    assert candidate["paired_days"] == 1
    assert candidate["comparison_complete"] is False
    assert candidate["harm_reduction_percent"] is None


def test_ranks_are_separate_by_information_and_ties_share_rank():
    rows = summarize([day("baseline", 1, 10), day("A", 1, 10),
                      day("oracle", 1, 1, mode="omniscient")], baseline="baseline")
    assert all(row["rank"] == 1 for row in rows)
    oracle = next(r for r in rows if r["algorithm"] == "oracle")
    assert oracle["same_information"] is False


def test_empty_days_are_not_zero_harm_patients():
    rows = summarize([day("baseline", 1, None, patients=0), day("baseline", 2, 10),
                      day("A", 1, None, patients=0), day("A", 2, 2)], baseline="baseline")
    candidate = next(r for r in rows if r["algorithm"] == "A")
    assert candidate["mean_harm"] == 2
    assert candidate["scored_days"] == 1
    assert candidate["paired_days"] == 1


def test_missing_day_disqualifies_candidate_and_failure_on_empty_baseline_day_counts():
    rows = summarize([day("baseline", 1, 10), day("baseline", 2, None, status="failed"),
                      day("A", 1, 0), day("A", 2, None, patients=0),
                      day("missing-day", 1, 0)], baseline="baseline")
    candidate = next(r for r in rows if r["algorithm"] == "A")
    assert candidate["comparison_complete"] is False
    assert candidate["mean_harm_difference"] is None
    missing = next(r for r in rows if r["algorithm"] == "missing-day")
    assert missing["eligible"] is False
    assert missing["rank"] is None
