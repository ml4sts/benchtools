'''
Tests for benchtools.report.

The logs are written by hand in the layout `benchtool run` uses, so the
tests don't need a model to be running.
'''
import json
import math
from pathlib import Path

import pandas as pd
import pytest
import yaml

from benchtools.benchmark import Bench
from benchtools.demo import copy_demo_files
from benchtools.report import (extract_answer, interval, load_results,
                               to_criteria)


def write_run(log_path, task, model, run_id, prompts):
    '''
    Write one logged run of a task.

    prompts maps prompt_id -> (prompt, response, error)
    '''
    run_dir = log_path / f'task_{task}' / model / run_id
    run_dir.mkdir(parents=True)
    (run_dir / 'run_info.yml').write_text(yaml.safe_dump(
        {'model': model, 'name': task, 'task_run_id': run_id}))
    for prompt_id, (prompt, response, error) in prompts.items():
        (run_dir / prompt_id).mkdir()
        log = {'task_name': task,
               'steps': {'0': {'prompt_id': prompt_id, 'prompt': prompt,
                               'response': response, 'error': error}}}
        (run_dir / prompt_id / 'log.json').write_text(json.dumps(log))


@pytest.fixture
def listbench(tmp_path):
    '''The listbench demo with one logged run of three of its tasks.'''
    copy_demo_files('listbench', tmp_path)
    bench_path = tmp_path / 'listbench'
    logs = bench_path / 'logs'
    write_run(logs, 'product', 'm1', '100', {
        'product_2-3': ('find the product of 2 and 3', '{"answer": 6}', None),
        'product_3-4': ('find the product of 3 and 4', '{"answer": 11}', None),
        # the scorer can't parse this response
        'product_5-5': ('find the product of 5 and 5', 'twenty five', None),
    })
    write_run(logs, 'symbol_dir', 'm1', '100', {
        'symbol_dir_^-carat-up': ('what direction does the ^ symbol point?',
                                  '{"name": "carat", "direction": "left"}',
                                  None),
    })
    # the model could not be reached
    write_run(logs, 'symbol', 'm1', '100', {
        'symbol_@-internet': ('what is the name for the following symbol? @',
                              '', 'Failed to connect to Ollama'),
    })
    return Bench.load(str(bench_path))


# --- helpers -----------------------------------------------------------------

@pytest.mark.parametrize('score, expected', [
    (1, {'score': 1.0}),
    (0.5, {'score': 0.5}),
    (True, {'score': 1.0}),
    ({'name': True, 'direction': False}, {'name': 1.0, 'direction': 0.0}),
    ({'a': {'b': 1, 'c': 0}}, {'a.b': 1.0, 'a.c': 0.0}),
])
def test_to_criteria(score, expected):
    assert to_criteria(score) == expected


@pytest.mark.parametrize('score', [None, 'yes', ('response', 'reference'),
                                   {'name': 'carat'}, {}])
def test_to_criteria_rejects_non_numbers(score):
    with pytest.raises(ValueError):
        to_criteria(score)


@pytest.mark.parametrize('response, expected', [
    ('{"answer": 6}', 6),
    ('{"name": "carat"}', '{"name": "carat"}'),
    ('not json', 'not json'),
    ('[1, 2]', [1, 2]),
])
def test_extract_answer(response, expected):
    assert extract_answer(response) == expected


def test_interval():
    result = interval(pd.Series([0.0, 1.0, 1.0, 1.0]))
    assert result['mean'] == 0.75
    assert result['n'] == 4
    assert 0 <= result['low'] < 0.75 < result['high'] <= 1


def test_interval_single_score_is_undefined():
    result = interval(pd.Series([1.0]))
    assert result['mean'] == 1.0
    assert math.isnan(result['low']) and math.isnan(result['high'])


# --- load_results ------------------------------------------------------------

def test_load_results_scores_each_prompt(listbench):
    prompts, _ = load_results(listbench)
    scores = prompts.set_index('prompt_id')['score']
    assert scores['product_2-3'] == 1.0
    assert scores['product_3-4'] == 0.0
    assert len(prompts) == 5


def test_load_results_splits_dict_scores_into_criteria(listbench):
    prompts, criteria = load_results(listbench)
    row = prompts.set_index('prompt_id').loc['symbol_dir_^-carat-up']
    # name is right, direction is wrong: the prompt scores the mean
    assert row['score'] == 0.5
    checks = criteria[criteria['prompt_id'] == 'symbol_dir_^-carat-up']
    assert dict(zip(checks['criterion'], checks['score'])) == {
        'name': 1.0, 'direction': 0.0}


def test_load_results_keeps_failures_out_of_scores(listbench):
    prompts, criteria = load_results(listbench)
    failed = prompts.set_index('prompt_id').loc[['product_5-5', 'symbol_@-internet']]
    assert failed['score'].isna().all()
    assert failed.loc['symbol_@-internet', 'error'] == 'Failed to connect to Ollama'
    assert 'could not score response' in failed.loc['product_5-5', 'error']
    assert not criteria['prompt_id'].isin(failed.index).any()


def test_load_results_extracts_answers(listbench):
    prompts, _ = load_results(listbench)
    assert prompts.set_index('prompt_id').loc['product_2-3', 'answer'] == 6


def test_load_results_uses_last_run(listbench):
    logs = listbench.benchmark_path + '/logs'
    write_run(Path(logs), 'product', 'm1', '200', {
        'product_2-3': ('find the product of 2 and 3', '{"answer": 5}', None),
    })
    prompts, _ = load_results(listbench)
    product = prompts[prompts['task'] == 'product']
    assert product['run'].unique().tolist() == ['200']
    assert product['score'].tolist() == [0.0]


def test_load_results_without_logs(tmp_path):
    copy_demo_files('listbench', tmp_path)
    bench = Bench.load(str(tmp_path / 'listbench'))
    prompts, criteria = load_results(bench)
    assert prompts.empty and criteria.empty
    assert 'score' in prompts.columns and 'criterion' in criteria.columns


def test_load_results_custom_log_path(tmp_path):
    '''run -l <path> writes into <path>/bench_<name>; reading <path> works'''
    copy_demo_files('listbench', tmp_path)
    bench = Bench.load(str(tmp_path / 'listbench'))
    custom = tmp_path / 'elsewhere'
    write_run(custom / 'bench_listbench', 'product', 'm1', '100', {
        'product_2-3': ('find the product of 2 and 3', '{"answer": 6}', None),
    })
    prompts, _ = load_results(bench, str(custom))
    assert prompts['score'].tolist() == [1.0]


def test_load_results_old_logs_none_error(tmp_path):
    """older logs wrote a clean step's error as the string 'None'"""
    copy_demo_files('listbench', tmp_path)
    bench = Bench.load(str(tmp_path / 'listbench'))
    write_run(tmp_path / 'listbench' / 'logs', 'product', 'm1', '100', {
        'product_2-3': ('find the product of 2 and 3', '{"answer": 6}', 'None'),
    })
    prompts, _ = load_results(bench)
    assert prompts['error'].isna().all()
    assert prompts['score'].tolist() == [1.0]


@pytest.mark.parametrize('invalid', [float('nan'), float('inf'), -0.1, 1.1, {'x': 2}])
def test_to_criteria_rejects_invalid_range(invalid):
    with pytest.raises(ValueError):
        to_criteria(invalid)


def test_failed_notebook_marks_report_stale(listbench, tmp_path, monkeypatch):
    from benchtools import report
    output = tmp_path / 'report'
    site = output / '_build' / 'html'
    site.mkdir(parents=True)
    (site / 'index.html').write_text('previous report')
    monkeypatch.setattr(report, '_require_build_tools', lambda: 'myst')
    def fail(*args, **kwargs):
        raise report.ReportError('notebook failed')
    monkeypatch.setattr(report, 'execute_report', fail)
    with pytest.raises(report.ReportError):
        report.build_report(listbench.benchmark_path, output_dir=output)
    assert 'earlier successful build' in (output / 'REPORT_BUILD_FAILED.txt').read_text()
    assert 'Report build failed' in (site / 'index.html').read_text()
    assert 'previous report' in (site / 'index.html').read_text()


def test_report_serve_hint_preserves_paths(listbench, tmp_path, monkeypatch):
    from click.testing import CliRunner
    from benchtools.cli import benchtool
    from benchtools import report
    monkeypatch.setattr(report, 'build_report', lambda *args, **kwargs: tmp_path)
    logs = tmp_path / 'saved logs'
    logs.mkdir()
    output = tmp_path / 'my report'
    result = CliRunner().invoke(benchtool, ['report', listbench.benchmark_path,
                                            '--log-path', str(logs), '--output', str(output)])
    assert result.exit_code == 0, result.output
    assert "--log-path '" + str(logs) + "'" in result.output
    assert "--output '" + str(output) + "'" in result.output
