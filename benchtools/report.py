'''
Build a report from a benchmark's logged runs.

`load_results` turns the output of `Bench.score` into tables for analysis.
`build_report` runs the report template in `assets/report/` on a benchmark
and builds it into a MyST site.
'''
import json
import math
import numbers
import os
import shutil
import subprocess
import sys
from importlib import resources
from pathlib import Path

import pandas as pd

from .benchmark import Bench

PROMPT_COLUMNS = ['model', 'task', 'run', 'prompt_id', 'step', 'prompt',
                  'response', 'answer', 'score', 'error']
CRITERIA_COLUMNS = ['model', 'task', 'run', 'prompt_id', 'step',
                    'criterion', 'score']


def to_criteria(score):
    '''
    Turn a scorer's output into a dict of named, numeric criteria.

    A scorer returns a number, a bool, or a dict of named checks (which may
    be nested). A single number is returned as {'score': value}.

    Raises
    ------
    ValueError
        if the score, or any part of it, is not a number or bool, or a dict
        is empty
    '''
    if isinstance(score, dict):
        if not score:
            raise ValueError('scorer returned an empty dict')
        out = {}
        for name, value in score.items():
            if isinstance(value, dict):
                out.update({f'{name}.{sub}': v
                            for sub, v in to_criteria(value).items()})
            else:
                out[name] = to_criteria(value)['score']
        return out
    if isinstance(score, numbers.Number):  # includes bool and numpy numbers
        value = float(score)
        if not math.isfinite(value) or not 0 <= value <= 1:
            raise ValueError(f'scorer returned {value}, outside the supported [0, 1] range')
        return {'score': value}
    raise ValueError(f'scorer returned {type(score).__name__}, not a number')


def extract_answer(response):
    '''
    Return the 'answer' field of a JSON response, or the response itself.
    '''
    try:
        parsed = json.loads(response)
    except (json.JSONDecodeError, TypeError):
        return response
    if isinstance(parsed, dict):
        return parsed.get('answer', response)
    return parsed


def load_results(bench, log_path=None, run='last'):
    '''
    Score a benchmark's logs and return them as two tables.

    Parameters
    ----------
    bench : Bench
        the benchmark the logs belong to
    log_path : str, optional
        where the logs are; defaults to the benchmark's logs folder
    run : str or list
        which runs to use, as in `Bench.score`: 'last', 'all' or run ids

    Returns
    -------
    prompts : pandas.DataFrame
        one row per prompt and step, with columns PROMPT_COLUMNS. `score`
        is the mean of the prompt's criteria. A prompt that failed (the
        model could not be reached, or the scorer could not handle the
        response) has `error` set and `score` empty.
    criteria : pandas.DataFrame
        one row per criterion of each scored prompt, with columns
        CRITERIA_COLUMNS
    '''
    if log_path is None:
        log_path = os.path.join(bench.benchmark_path, 'logs')
    if not os.path.isdir(log_path):
        return (pd.DataFrame(columns=PROMPT_COLUMNS),
                pd.DataFrame(columns=CRITERIA_COLUMNS))

    prompt_rows, criteria_rows = [], []
    for scored_run in bench.score(log_path=log_path, run=run):
        for step_id, step in scored_run['steps'].items():
            key = dict(model=scored_run['model'],
                       task=scored_run['task_name'],
                       run=str(scored_run['task_run_id']),
                       prompt_id=step['prompt_id'],
                       step=step_id)
            row = dict(key, prompt=step['prompt'],
                       response=step.get('response') or '',
                       answer=None, score=None, error=None)

            # older logs wrote a clean step's error as the string 'None'
            if step.get('error') not in (None, '', 'None'):
                row['error'] = str(step['error'])
            elif step.get('score_error'):
                row['error'] = f"could not score response: {step['score_error']}"
            elif not row['response']:
                row['error'] = 'empty response'
            else:
                row['answer'] = extract_answer(row['response'])
                try:
                    criteria = to_criteria(step.get('score'))
                except ValueError as e:
                    row['error'] = f'could not score response: {e}'
                else:
                    row['score'] = sum(criteria.values()) / len(criteria)
                    criteria_rows += [dict(key, criterion=name, score=value)
                                      for name, value in criteria.items()]
            prompt_rows.append(row)

    prompts = pd.DataFrame(prompt_rows, columns=PROMPT_COLUMNS)
    prompts['score'] = prompts['score'].astype(float)
    criteria = pd.DataFrame(criteria_rows, columns=CRITERIA_COLUMNS)
    return prompts, criteria


def interval(scores):
    '''
    Mean of `scores` with an approximate 95% interval, clipped to [0, 1].

    Uses mean +/- 1.96 standard errors. With one score the interval is
    undefined (NaN).
    '''
    n = len(scores)
    mean = scores.mean()
    if n < 2:
        # max/min would turn NaN into 0 and 1, a full-width interval
        low = high = float('nan')
    else:
        half = 1.96 * scores.std(ddof=1) / math.sqrt(n)
        low, high = max(0.0, mean - half), min(1.0, mean + half)
    return pd.Series({'mean': mean, 'n': n, 'low': low, 'high': high})


# ---------------------------------------------------------------------------
# building the report site

class ReportError(Exception):
    '''The report could not be built.'''


class NodeMissingError(ReportError):
    '''MyST needs Node.js, which is not installed.'''


NODE_MISSING_MESSAGE = (
    'MyST, which builds the report site, needs Node.js, and it is not '
    'installed.\n'
    'Either install Node.js (https://nodejs.org), or let MyST download a '
    'private copy of it by building again with --install-node '
    '(build_report(..., install_node=True) from Python).')

# mystmd's pip package asks before downloading Node.js; this environment
# variable answers that question ahead of time
MYSTMD_NODE_KEY = 'MYSTMD_ALLOW_NODEENV'


def report_title(benchmark_path):
    '''The report's title, from the benchmark's title or name.'''
    info = Bench.load_info(str(benchmark_path))
    return str(info.get('title') or info['bench_name']).strip() + ' Report'


def _template_files():
    return resources.files('benchtools').joinpath('assets', 'report')


def _require_build_tools():
    '''Check the optional packages and the myst command are available.'''
    missing = []
    for module in ['jupytext', 'nbclient', 'nbformat', 'ipykernel',
                   'plotly', 'mistune', 'jinja2']:
        try:
            __import__(module)
        except ImportError:
            missing.append(module)
    if missing:
        raise ReportError('Building a report needs packages that are not '
                          f'installed: {", ".join(missing)}.\n'
                          'Reinstall Bench Tools to get them: pip install benchtools')
    myst = shutil.which('myst')
    if myst is None:
        raise ReportError('Building a report needs the myst command.\n'
                          'Reinstall Bench Tools to get it: pip install benchtools '
                          '(or: pip install mystmd)')
    return myst


def execute_report(benchmark_path, log_path=None, output_dir=None):
    '''
    Run the report template on a benchmark and save the executed notebook.

    The notebook runs with the same Python that is running this function,
    so it sees the same benchtools install.

    Parameters
    ----------
    benchmark_path : str
        the benchmark folder
    log_path : str, optional
        where the logs are; defaults to the benchmark's logs folder
    output_dir : str, optional
        where to write the report; defaults to <benchmark_path>/report

    Returns
    -------
    Path
        the executed notebook, `<output_dir>/report.ipynb`

    Raises
    ------
    ReportError
        if a cell of the template fails
    '''
    import jupytext
    import nbformat
    from jupyter_client.manager import KernelManager
    from nbclient import NotebookClient
    from nbclient.exceptions import CellExecutionError

    benchmark_path = Path(benchmark_path).resolve()
    output_dir = Path(output_dir or benchmark_path / 'report').resolve()
    output_dir.mkdir(parents=True, exist_ok=True)

    with resources.as_file(_template_files().joinpath('report.md')) as template:
        notebook = jupytext.read(template)

    # the page title, as front matter in the first cell, which is where
    # MyST looks for it in a notebook
    notebook.cells.insert(0, nbformat.v4.new_markdown_cell(
        f'---\ntitle: {json.dumps(report_title(benchmark_path))}\n---'))

    # the template reads where the benchmark and its logs are from these
    env = {'BENCH_PATH': str(benchmark_path)}
    if log_path:
        env['BENCH_LOG_PATH'] = str(Path(log_path).resolve())

    # start the kernel with this Python, not whichever `python` a Jupyter
    # kernelspec happens to point at
    kernel = KernelManager(kernel_name='python3')
    kernel.kernel_spec.argv = [sys.executable, '-m', 'ipykernel_launcher',
                               '-f', '{connection_file}']
    kernel.kernel_spec.env = {**kernel.kernel_spec.env, **env}

    client = NotebookClient(notebook, km=kernel, timeout=600,
                            resources={'metadata': {'path': str(output_dir)}})
    try:
        # the kernel's own log messages (e.g. transport warnings) are noise
        # here; errors in cells still come back through the client
        client.execute(stderr=subprocess.DEVNULL)
    except CellExecutionError as e:
        raise ReportError(f'The report template failed to run:\n{e}') from e

    executed = output_dir / 'report.ipynb'
    jupytext.write(notebook, executed)
    return executed


def build_report(benchmark_path, log_path=None, output_dir=None,
                 install_node=False):
    '''
    Build a report site for a benchmark.

    Runs the report template on the benchmark's logs, then builds the
    executed notebook into a MyST site.

    Parameters
    ----------
    benchmark_path : str
        the benchmark folder
    log_path : str, optional
        where the logs are; defaults to the benchmark's logs folder
    output_dir : str, optional
        where to write the report; defaults to <benchmark_path>/report
    install_node : bool
        if Node.js (which MyST needs) is not installed, let MyST download a
        private copy of it; otherwise a missing Node.js raises
        NodeMissingError

    Returns
    -------
    Path
        the folder holding the built site (`<output_dir>/_build/html`)

    Raises
    ------
    NodeMissingError
        if Node.js is not installed and install_node is False
    ReportError
        if the report could not be built for another reason
    '''
    myst = _require_build_tools()
    benchmark_path = Path(benchmark_path).resolve()
    if not (benchmark_path / 'bench_info.yml').is_file():
        raise ReportError(f'{benchmark_path} is not a benchmark folder '
                          '(it has no bench_info.yml)')
    output_dir = Path(output_dir or benchmark_path / 'report').resolve()

    site = output_dir / '_build' / 'html'
    stale = output_dir / 'REPORT_BUILD_FAILED.txt'
    try:
        execute_report(benchmark_path, log_path, output_dir)
    except Exception as exc:
        output_dir.mkdir(parents=True, exist_ok=True)
        stale.write_text('The last report build failed. Any existing site is from an earlier successful build.\n'
                         f'Reason: {exc}\n')
        index = site / 'index.html'
        if index.exists():
            index.write_text('<div role=\"alert\" style=\"padding:1rem;background:#fff0b3;color:#412b00;font-weight:bold\">Report build failed; this is an earlier report.</div>\n' + index.read_text())
        raise

    with resources.as_file(_template_files().joinpath('myst.yml')) as config:
        # a JSON string is a valid, quoted YAML string
        myst_config = config.read_text().replace(
            '{{ title }}', json.dumps(report_title(benchmark_path)))
    (output_dir / 'myst.yml').write_text(myst_config)
    (output_dir / '.gitignore').write_text('_build/\n')

    # clear the last site so a failed build can't leave it looking current
    # (the rest of _build holds MyST's downloaded theme, which is kept)
    shutil.rmtree(site, ignore_errors=True)
    # answer mystmd's "install Node.js?" question, which it would otherwise
    # wait on forever, unless the user has answered it themselves
    env = dict(os.environ)
    declined_node = False
    if shutil.which('node') is None and MYSTMD_NODE_KEY not in env:
        env[MYSTMD_NODE_KEY] = 'yes' if install_node else 'no'
        declined_node = not install_node
    if install_node and 'SSL_CERT_FILE' not in env:
        # Python from the python.org macOS installer has no trusted
        # certificates until "Install Certificates" is run, so downloading
        # Node.js fails; certifi's bundle (installed with requests) fixes that
        try:
            import certifi
            env['SSL_CERT_FILE'] = certifi.where()
        except ImportError:
            pass
    built = subprocess.run([myst, 'build', '--html'], cwd=output_dir, env=env,
                           stdin=subprocess.DEVNULL, capture_output=True, text=True)
    if declined_node and 'Node.js (node) is required' in built.stdout + built.stderr:
        stale.write_text('The last report build failed: Node.js is missing.\n')
        raise NodeMissingError(NODE_MISSING_MESSAGE)
    if built.returncode != 0 or not (site / 'index.html').exists():
        stale.write_text('The last report build failed. Any existing site is from an earlier successful build.\n'
                         + built.stdout[-2000:] + built.stderr[-2000:])
        raise ReportError('MyST could not build the site:\n'
                          + built.stdout[-2000:] + built.stderr[-2000:])
    stale.unlink(missing_ok=True)
    return site
