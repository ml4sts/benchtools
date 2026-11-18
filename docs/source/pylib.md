---
jupytext:
  formats: ipynb,md:myst
  text_representation:
    extension: .md
    format_name: myst
    format_version: 0.13
    jupytext_version: 1.15.1
kernelspec:
  display_name: Python 3 (ipykernel)
  language: python
  name: python3
---


# Library

## A tiny example

we can create a tiny benchmark programmatically
```{code-cell}
from benchtools import Bench

tiny_bench = Bench('Tiniest Demo', concept ='the simplest test')
```

we can also create a simple task programmatically
```{code-cell}
from benchtools import Task

tt = Task('greeting','Hello there','hi', 'contains')
```


```{code-cell}
response = tt.run()
```

```{code-cell}
tt.score_response(response)
```

```{code-cell}
tiny_bench.add_task(tt)
```

There are multiple ways to creating a Task object

We can load an existing task folder
```
add_task = Task.from_txt_csv('folderbench/tasks/add')
tiny_bench.add_task(add_task)
```

::::{notice}
the above can be done after having installed the demo benchmark "folderbench" on the same path we are running Python from using the CLI
:::::::

For demo purposes we delete the folder, if it exists, before running. 
```{code-cell} bash
rm  -rf tiniest_demo
```

We create a new folder for a benchmark to store it in the file system
```{code-cell}
tiny_bench.initialize_dir()
tiny_bench.run()
```

We can also load an existing yaml task
```{code-cell} python
pre_built_yml = Bench.from_yaml('listbench/')
pre_built_yml.written
```

::::{notice}
similarly, the above can be done after having installed the demo benchmark "listbench" on the same path we are running Python from using the CLI
:::::::

we can access individual tasks, for example:

```{code-cell} python
print(pre_built_yml.tasks['product'].variant_values)
```

```
[{'a': 2, 'b': 3}, {'a': 3, 'b': 4}, {'a': 5, 'b': 5}]
```

Make sure `ollama` is running in advence on your system to run the benchmark

```{code-cell}
pre_built_yml.run()
```

Logs will be found in `logs/`


## Task class
```{eval-rst}
.. autoclass:: benchtools.task.Task
    :members:
```

## Benchmark class
```{eval-rst}
.. autoclass:: benchtools.benchmark.Bench
    :members:
```

## Runner class
```{eval-rst}
.. automodule:: benchtools.runner
    :members:
```

## Logger class
```{eval-rst}
.. autoclass:: benchtools.logger.Logger
    :members:
```

## BetterBench
```{eval-rst}
.. autoclass:: benchtools.betterbench.BetterCheckList
    :members:
```

## Reports

`benchtool report` builds an interactive report of a benchmark's results.
`load_results` gives the same scored results as two pandas tables, for your
own analysis. Building the report site needs the report extras:
`pip install "benchtools[report]"`.

```{eval-rst}
.. automodule:: benchtools.report
    :members: load_results, build_report, execute_report, to_criteria, extract_answer, interval
```
