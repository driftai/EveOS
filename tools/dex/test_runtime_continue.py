"""Bounded pure controls; actual exact acquisition is exercised separately."""
from copy import deepcopy
import unittest
from runtime_continue import (ARGUMENT, OFFSETS, OPS, transfer_matches, verify_environment,
                              PATTERN, ROUTE, IMPORT_NAME, verify_measurement)


def fragment():
    return [dict(frame=1,iteration=7+(i==7),offset=offset,instruction=op,args=ARGUMENT)
            for i,(offset,op) in enumerate(zip(OFFSETS,OPS))]


class RuntimeContinueTests(unittest.TestCase):
    def test_only_exact_same_frame_iteration_transfer(self):
        good=fragment()
        self.assertEqual(transfer_matches(good),[good])
        controls=[good[:1],good[-2:-1],good[:-1]]
        for key,value in [('frame',2),('iteration',8),('offset',158),('instruction','NOP'),('args','other')]:
            wrong=deepcopy(good); wrong[-2][key]=value; controls.append(wrong)
        for i,wrong in enumerate(controls):
            with self.subTest(i=i): self.assertEqual(transfer_matches(wrong),[])
        self.assertEqual(transfer_matches(good),[good])

    def test_typed_route_refuses_mixed_or_wrong_identity(self):
        env=dict(registeredTestPattern=PATTERN,captureMode='fresh-interpreter-continue-transfer',
                 continueRoute=ROUTE,tests=1,successfulTests=[IMPORT_NAME],typedContinue={})
        verify_environment(env)
        for k,v in [('registeredTestPattern','test*.py'),('captureMode','fresh-interpreter'),
                    ('successfulTests',['wrong']),('tests',True),('importContrast',{})]:
            with self.subTest(k=k):
                with self.assertRaises(ValueError): verify_environment(dict(env,**{k:v}))

    def test_typed_measurement_never_relabels_ordinary_position(self):
        unit=dict(kind='Continue',line=213,column=20,endLine=213,endColumn=28,ordinal=156,observation='UNKNOWN')
        m=dict(language='python',units=[unit]+[dict(kind='Expr') for _ in range(256)])
        self.assertEqual(verify_measurement(m,{}),'statement-156')
        with self.assertRaises(ValueError): verify_measurement(m,{'statement-156':[213,20,213,28,'NOP']})
        with self.assertRaises(ValueError): verify_measurement(dict(m,units=m['units'][:-1]),{})
