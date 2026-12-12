"""Source-bound CLI documentation controls; commands and fixtures are never launched."""
import unittest


class DocumentationCLI(unittest.TestCase):
    def test_written_cli_options_survive_documentation_only_values_without_new_negative_claims(self):
        from documentation_observations import command_references

        path='tools/runner.py'
        parser="import argparse\np=argparse.ArgumentParser()\np.add_argument('--out')\np.add_argument('--profile')\np.parse_args()"
        documented=[
            r'python -B tools/runner.py --profile quick --out "$HOME\Downloads\Example Path" --missing',
            'python -B tools/runner.py --out <new diagnostic directory> --profile quick',
            'python -B tools/runner.py --out <value --not-an-option>',
            r'python -B tools/runner.py --out "$OTHER\Unknown" --profile quick',
            'python -B tools/runner.py --out <input> > other.txt',
        ]
        rows=command_references(documented,{path:{'mode':'100644'}},lambda _:parser)
        self.assertEqual([(r['observed'],r['absent'],r['unconfirmed']) for r in rows],[
            (['--out','--profile'],[],['--missing']),
            (['--out','--profile'],[],[]),
            (['--out'],[],[]),
            ([],[],['--out','--profile']),
            ([],[],['--out']),
        ])

    def test_documented_subcommand_fallback_reports_only_direct_written_options(self):
        from documentation_observations import command_references

        source="""import argparse
def main():
    p=argparse.ArgumentParser()
    sub=p.add_subparsers(dest='name')
    audit=sub.add_parser('audit')
    for key in ('repo','out'):
        audit.add_argument('--'+key)
    audit.add_argument('--verbose',action='store_true')
    other=sub.add_parser('other')
    other.add_argument('--unrelated')
    group=audit.add_mutually_exclusive_group()
    group.add_argument('--group-only')
    opts=p.parse_args()
if __name__=='__main__':
    main()
"""
        path='tools/fixture.py'
        command=f'python {path} audit --repo . --out <report path> --verbose --unrelated --group-only'
        expected=(['--out','--repo','--verbose'],[],['--group-only','--unrelated'])
        for variant,observed in ((source,expected[0]),
                (source.replace("    other=sub", "    del audit\n    other=sub"),[]),
                (source.replace("    other=sub", "    audit.add_argument=custom\n    other=sub"),[])):
            row,=command_references([command],{path:{'mode':'100644'}},lambda _:variant)
            self.assertEqual(row['observed'],observed)
            self.assertEqual(row['absent'],[])
            self.assertEqual(row['unconfirmed'],expected[2] if observed else row['options'])
