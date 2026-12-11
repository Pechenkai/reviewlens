import argparse
import json

import pytest

from experiments import compare_models as runner
from reviewlens_ml import PipelineResult, ReviewInput
from reviewlens_ml.llm.client import LLMError
from reviewlens_ml.schemas import AnalysisSummary, LLMUsage

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def experiment(tmp_path, monkeypatch):
    profiles = tmp_path / "profiles.json"
    profiles.write_text(
        json.dumps(
            [
                {
                    "name": "gemini",
                    "api_key_env": "TEST_ML_API_KEY",
                    "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
                    "model": "gemini-3.1-flash-lite",
                }
            ]
        )
    )
    data = tmp_path / "input.csv"
    data.write_text("id,text\nabc,Works well\n")
    monkeypatch.setenv("TEST_ML_API_KEY", "local-test-key")
    return argparse.Namespace(
        profiles=profiles,
        input=data,
        count=1,
        cache_dir=tmp_path / "cache",
        split=None,
        confirm_free_network=False,
        variant="a1",
        prompt_version="v1",
        frozen_extraction=None,
        run_id=None,
    )


async def test_confirmation_gates_uncached_comparison(experiment):
    with pytest.raises(LLMError, match="confirm-free-network"):
        await runner.compare(experiment)
    assert not experiment.cache_dir.exists()


async def test_offline_cache_replay_ignores_key_and_never_reruns_analysis(
    experiment, monkeypatch
):
    calls = []

    async def fake_analyze(reviews, config, *, client, grouper, on_stage, **_):
        calls.append(reviews)
        on_stage("preprocessing")
        on_stage("extraction")
        on_stage("clustering")
        await grouper([], client, config)
        on_stage("aggregation")
        return PipelineResult(
            extraction=[],
            issues=[],
            summary=AnalysisSummary(
                total_reviews=1,
                negative_reviews=None,
                reviews_with_issues=0,
                average_rating=None,
                total_issues=0,
                duration_seconds=1,
            ),
            usage=LLMUsage(input_tokens=42, output_tokens=8),
        )

    monkeypatch.setattr(runner, "analyze", fake_analyze)
    experiment.confirm_free_network = True
    await runner.compare(experiment)
    [cache] = experiment.cache_dir.glob("*.json")
    assert "local-test-key" not in cache.read_text()
    result = runner.SavedExperiment.model_validate_json(cache.read_bytes())
    assert result.original_reviews == [ReviewInput(id="abc", text="Works well")]
    assert set(result.stage_seconds) == {
        "preprocessing",
        "extraction",
        "grouping",
        "summarization",
        "aggregation",
    }
    assert all(seconds >= 0 for seconds in result.stage_seconds.values())
    assert result.retry_count == result.generation_calls == result.requests == 0
    assert result.configuration["llm"]["model"] == "gemini-3.1-flash-lite"
    assert result.prompt_hashes == runner.prompt_hashes()
    monkeypatch.delenv("TEST_ML_API_KEY")
    experiment.confirm_free_network = False
    await runner.compare(experiment)
    assert calls == [[ReviewInput(id="abc", text="Works well")]]


def test_fingerprint_changes_with_input_or_config_but_not_credentials():
    first = runner.OpenAICompatibleSettings(api_key="first")
    second = runner.OpenAICompatibleSettings(api_key="second")
    config = runner.PipelineConfig()
    reviews = [ReviewInput(id="a", text="One")]
    assert runner.fingerprint(reviews, first, config) == runner.fingerprint(
        reviews, second, config
    )
    assert runner.fingerprint(reviews, first, config) != runner.fingerprint(
        [ReviewInput(id="a", text="Two")], first, config
    )
    assert runner.fingerprint(reviews, first, config) != runner.fingerprint(
        reviews, first, runner.PipelineConfig(batch_size=10)
    )


def test_split_only_selects_fixed_holdout_ids(tmp_path):
    source = tmp_path / "source.csv"
    source.write_text("id,text\ntuning,Old\nkeep-1,New\nkeep-2,Newer\n")
    result = runner.load_reviews(source, 2, {"keep-1", "keep-2"})
    assert [row.id for row in result] == ["keep-1", "keep-2"]


def test_profile_validation_does_not_echo_accidental_secret(
    tmp_path, monkeypatch, capsys
):
    profiles = tmp_path / "bad.json"
    profiles.write_text(
        json.dumps(
            [
                {
                    "name": "gemini",
                    "api_key": "do-not-echo-this-key",
                    "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
                    "model": "gemini-3.1-flash-lite",
                }
            ]
        )
    )
    source = tmp_path / "source.csv"
    source.write_text("id,text\na,x\n")
    monkeypatch.setattr(
        "sys.argv",
        [
            "compare",
            "--input",
            str(source),
            "--profiles",
            str(profiles),
            "--count",
            "1",
        ],
    )
    with pytest.raises(SystemExit) as exc:
        runner.main()
    assert exc.value.code == 1
    assert "do-not-echo-this-key" not in capsys.readouterr().err


async def test_a2_demands_frozen_extraction_before_network(experiment):
    experiment.variant = "a2"
    experiment.confirm_free_network = True
    with pytest.raises(ValueError, match="frozen-extraction"):
        await runner.compare(experiment)
    assert not experiment.cache_dir.exists()


def test_frozen_extraction_matches_originals_and_affects_run_cache(tmp_path):
    original = ReviewInput(id="original", text="First")
    saved = runner.SavedExperiment(
        extraction=[runner.ExtractionResult(review_id=original.id, complaints=[])],
        issues=[],
        summary=AnalysisSummary(
            total_reviews=1,
            negative_reviews=None,
            reviews_with_issues=0,
            average_rating=None,
            total_issues=0,
            duration_seconds=0.1,
        ),
        usage=LLMUsage(),
        fingerprint="existing",
        model="gemini-3.1-flash-lite",
        provider_route="Gemini",
        requests=1,
        original_reviews=[original],
    )
    path = tmp_path / "source.json"
    path.write_text(saved.model_dump_json())
    frozen, sha, _, _ = runner.load_frozen_extraction(path, [original])
    assert frozen == saved.extraction
    with pytest.raises(ValueError, match="различаются"):
        runner.load_frozen_extraction(
            path, [original.model_copy(update={"text": "Other"})]
        )
    settings = runner.OpenAICompatibleSettings(api_key="local")
    config = runner.PipelineConfig()
    base = runner.fingerprint(
        [original], settings, config, extraction_sha256=sha, run_id="1"
    )
    assert base != runner.fingerprint(
        [original], settings, config, extraction_sha256=sha, run_id="2"
    )
    assert base != runner.fingerprint(
        [original], settings, config, extraction_sha256="changed", run_id="1"
    )


async def test_failed_comparison_preserves_sanitized_telemetry_without_caching(
    experiment, monkeypatch
):
    async def failing_analysis(*args, **kwargs):
        raise LLMError("sensitive-example")

    monkeypatch.setattr(runner, "analyze", failing_analysis)
    experiment.confirm_free_network = True
    with pytest.raises(LLMError):
        await runner.compare(experiment)
    [only_file] = experiment.cache_dir.glob("*.json")
    assert only_file.name.endswith(".failed.json")
    assert "sensitive-example" not in only_file.read_text()
    assert json.loads(only_file.read_text())["reason"] == "LLMError"
