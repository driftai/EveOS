"""Literal DEX guide commands must parse without invoking any command."""
import argparse
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
import re
import shlex
import unittest
from unittest.mock import patch

import dex
from documentation_observations import PYTHON_COMMAND
from markdown_fragments import document_lines


class ParserCaptured(BaseException):
    pass


class DiscoveryExamples(unittest.TestCase):
    def test_literal_dex_documentation_examples_parse_without_dispatch(self):
        captured = []

        def capture(parser, *args, **kwargs):
            # Stop at the real CLI parse boundary, before any command dispatch.
            captured.append(parser)
            raise ParserCaptured

        with patch.object(argparse.ArgumentParser, 'parse_args', capture), self.assertRaises(ParserCaptured):
            dex.main()
        self.assertEqual(len(captured), 1)
        parser = captured[0]
        commands = next(action.choices for action in parser._actions
                        if isinstance(action, argparse._SubParsersAction))
        self.assertTrue({'inventory', 'freshness', 'advisory-cell'} <= commands.keys())
        root = Path(__file__).resolve().parents[2]
        docs = sorted(Path(__file__).parent.glob('*.md')) + sorted((root / 'docs/dex').glob('*.md'))
        seen = set()
        for doc in docs:
            for number, line in document_lines(doc.read_text(encoding='utf-8').splitlines(), command_examples=True):
                if '<!--' in line:
                    continue
                for span in [line.strip(), *re.findall(r'(?<![\\\x60])\x60([^\x60]+)\x60(?!\x60)', line)]:
                    match = PYTHON_COMMAND.fullmatch(span)
                    if not match or match['path'] != 'tools/dex/dex.py':
                        continue
                    if span.endswith('\\') or any(token in span for token in ('&&', '||', ';', '|', '$', '<', '>')):
                        continue  # Templates, shell interpolation and continuations are not literal examples.
                    with self.subTest(document=doc.relative_to(root).as_posix(), line=number):
                        words = shlex.split(span, comments=True)
                        args = words[words.index(match['path']) + 1:]
                        if not args:
                            continue
                        seen.add(args[0])
                        out, err = StringIO(), StringIO()
                        with redirect_stdout(out), redirect_stderr(err):
                            try:
                                parser.parse_args(args)
                            except SystemExit as error:
                                self.assertEqual(error.code, 0, err.getvalue())
        self.assertTrue({'freshness', 'advisory-cell'} <= seen)
