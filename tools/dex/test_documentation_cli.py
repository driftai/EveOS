"""Source-bound CLI documentation controls; commands and fixtures are never launched."""
import unittest


class DocumentationCLI(unittest.TestCase):
    def test_explicit_boot_responsibility_is_not_a_fenced_sample_or_inferred_omission(self):
        from markdown_reference_evidence import BOOT_GUIDE_CLAIM, boot_guide_claims

        visible=['',*BOOT_GUIDE_CLAIM,'','Next instruction.']
        self.assertEqual(boot_guide_claims(visible),(2,3))
        for altered in (
            ['```md',*visible,'```'], ['<!--',*visible,'-->'], visible+visible,
            visible[:2], [*visible[:2],visible[2].replace('now loads','assembles')],
        ):
            self.assertEqual(boot_guide_claims(altered),())

    def test_boot_roles_share_identity_and_fail_closed_when_a_boundary_moves(self):
        from types import SimpleNamespace
        from markdown_reference_evidence import (BOOT_GUIDE,BOOT_GUIDE_EVALUATOR,BOOT_GUIDE_MARKDOWN,
            BOOT_GUIDE_PINS,BOOT_GUIDE_REVISION,boot_guide_witness)

        exact={path:dict(mode='100644',oid=oid) for path,oid in BOOT_GUIDE_PINS.items()}
        exact.update({path:dict(mode='100644',oid=oid) for path,oid in (
            (BOOT_GUIDE,BOOT_GUIDE_REVISION),(BOOT_GUIDE_EVALUATOR,'1'*40),(BOOT_GUIDE_MARKDOWN,'2'*40))})
        source=SimpleNamespace(exact=exact,_boot_guide_claims=(105,106))
        script=boot_guide_witness(source,'js/script-loader.js')
        style=boot_guide_witness(source,'js/style-loader.js')
        self.assertEqual(script['claimSha256'],style['claimSha256'])
        self.assertFalse(style['wholeClauseCarried'])
        self.assertNotEqual(script['membershipSha256'],style['membershipSha256'])
        for peer in ('js/style-loader.js','js/config/manifest/styles.js'):
            saved=exact[peer]
            exact[peer]=dict(mode='100644',oid='4'*40)
            self.assertIsNone(boot_guide_witness(source,'js/style-loader.js'))
            self.assertEqual(boot_guide_witness(source,'js/script-loader.js'),script)
            exact[peer]=saved
        exact['js/config/manifest.js']=dict(mode='100644',oid='3'*40)
        self.assertIsNone(boot_guide_witness(source,'js/script-loader.js'))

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
        expected=(['--group-only','--out','--repo','--verbose'],[],['--unrelated'])
        for variant,observed in ((source,expected[0]),
                (source.replace("    other=sub", "    del audit\n    other=sub"),[]),
                (source.replace("    other=sub", "    audit.add_argument=custom\n    other=sub"),[])):
            row,=command_references([command],{path:{'mode':'100644'}},lambda _:variant)
            self.assertEqual(row['observed'],observed)
            self.assertEqual(row['absent'],[])
            self.assertEqual(row['unconfirmed'],expected[2] if observed else row['options'])

    def test_selected_loop_group_and_guarded_module_have_no_negative_authority(self):
        from documentation_observations import literal_cli_options
        source="""import argparse
def main():
    p=argparse.ArgumentParser()
    sub=p.add_subparsers()
    for key in ('list','check'):
        cmd=sub.add_parser(key)
        if key=='check':
            group=cmd.add_mutually_exclusive_group(required=True)
            group.add_argument('--strict')
        else:
            cmd.add_argument('--long')
    opts=p.parse_args()
if __name__=='__main__':
    main()
"""
        for key,flags in [('list',{'--long'}),('check',{'--strict'}),('missing',set())]:
            self.assertEqual(literal_cli_options(source,(key,)),(flags,False,True))
        for altered in (source.replace("key=='check'","enabled"),
                        source.replace("('list','check')","commands"),
                        source.replace('group.add_argument','group=other; group.add_argument'),
                        source.replace('cmd=sub','key="list"; cmd=sub')):
            self.assertFalse(literal_cli_options(altered,('check',))[0])
        module="""import argparse
if __name__=='__main__':
    p=argparse.ArgumentParser()
    for k in ('repo','out'): p.add_argument('--'+k)
    p.add_argument('--ref')
    opts=p.parse_args()
    p.add_argument('--late')
"""
        self.assertEqual(literal_cli_options(module),({'--ref','--repo','--out'},False,True))
        for altered in (module.replace('p.parse_args','other.parse_args'),
                        module.replace('for k','p=other;\n    for k'),
                        module.replace("('repo','out')","dynamic"),
                        module.replace("if __name__", "argparse=other\nif __name__")):
            self.assertIsNone(literal_cli_options(altered))

    def test_reviewed_import_requires_both_exact_sources_and_carries_dependency(self):
        from documentation_observations import command_references
        from pathlib import Path
        root=Path(__file__).resolve().parents[2]
        owner='tools/dex/dex.py'
        helper='tools/dex/producer_batches.py'
        exact={p:{'mode':'100644'} for p in (owner,helper)}
        lines=[f'python {owner} produce-cell-assessments --jobs 2 --out path --registry-sha256 pin --other']
        for changed in (None,helper,owner):
            row,=command_references(lines,exact,lambda p:(root/p).read_text(encoding='utf-8')+
                                    ('# changed' if p==changed else ''))
            self.assertEqual(row.get('helper'),None if changed else helper)
            self.assertEqual(row['observed'],[] if changed else ['--jobs','--out','--registry-sha256'])
            self.assertEqual(row['absent'],[])
