import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "..", "plugin", "intent"))

import ears  # noqa: E402

RR = {"CONTROL SYSTEM", "ENGINE CONTROL SYSTEM"}


class TestParse(unittest.TestCase):
    def ok(self, text, pattern, systems=RR):
        p = ears.parse(text, systems)
        self.assertTrue(p.ok, (text, p.errors))
        self.assertEqual(p.pattern, pattern, text)

    def bad(self, text, code, systems=RR):
        p = ears.parse(text, systems)
        self.assertFalse(p.ok, text)
        self.assertTrue(any(e.startswith(code) for e in p.errors), (text, code, p.errors))

    def test_re09_examples_pass(self):
        self.ok("The control system shall prevent engine overspeed.", "ubiquitous")
        self.ok("When continuous ignition is commanded by the aircraft, the control system shall switch on continuous ignition.", "event-driven")
        self.ok("If the computed airspeed fault flag is set, then the control system shall use modelled airspeed.", "unwanted-behaviour")
        self.ok("While the aircraft is in-flight, the control system shall maintain engine fuel flow above 12 lbs/sec.", "state-driven")
        self.ok("During thrust reverser door translation, the control system shall limit thrust to minimum idle.", "state-driven")
        self.ok("Where the control system includes an overspeed protection function, the control system shall test the availability of the overspeed protection function prior to aircraft dispatch.", "optional-feature")
        self.ok("While the aircraft is on-ground, when reverse thrust is commanded, the control system shall enable deployment of the thrust reverser.", "complex(while+when)")
        self.ok("While the aircraft is in-flight, if reverse thrust is commanded, then the control system shall inhibit thrust reverser deployment.", "complex(while+if)")
        self.ok("When selecting idle setting, if aircraft data is unavailable, then the control system shall select Approach Idle.", "complex(when+if)")
        self.ok("The engine control system shall not cause unacceptable thrust or power oscillations.", "ubiquitous")

    def test_failures_are_caught(self):
        self.bad("The control system should prevent engine overspeed.", "NO_SHALL")
        self.bad("The control system must prevent overspeed.", "NO_SHALL")
        self.bad("If the fault flag is set, the control system shall use modelled airspeed.", "IF_WITHOUT_THEN")
        self.bad("When ignition is commanded, while on ground, the control system shall ignite.", "CLAUSE_ORDER")
        self.bad("The system shall prevent engine overspeed.", "GENERIC_SYSTEM")
        self.bad("The fuel pump shall prime.", "UNKNOWN_SYSTEM")
        self.bad("The control system shall prime the pump and the control system shall log it.", "MULTI_SHALL")
        self.bad("Users shall log in.", "BAD_SUBJECT")
        self.bad("The control system shall prime the pump", "NO_FINAL_PERIOD")
        self.bad("Because of noise, the control system shall filter input.", "UNKNOWN_CLAUSE")

    def test_slots(self):
        p = ears.parse("The engine control system shall not cause oscillations.", RR)
        self.assertTrue(p.negated)
        self.assertEqual(p.response, "cause oscillations")

    def test_caps_glossary_subject(self):
        text = "When a SKILL searches memory, the SKILL shall request twice the drawers it needs."
        p = ears.parse(text, {"SKILL"})
        self.assertTrue(p.ok, p.errors)
        self.assertEqual(p.pattern, "event-driven")
        self.assertEqual(p.system, "SKILL")
        q = ears.parse(text, {"MEMORY HUB"})
        self.assertFalse(q.ok)
        self.assertTrue(any(e.startswith("UNKNOWN_SYSTEM") for e in q.errors), q.errors)


class TestSmells(unittest.TestCase):
    def test_weak_word_compound_passive_long(self):
        text = "The control system shall quickly start and stop."
        out = ears.smells(text, ears.parse(text, RR))
        self.assertTrue(any(s.startswith("WEAK_WORD") for s in out), out)
        self.assertTrue(any(s.startswith("COMPOUND_RESPONSE") for s in out), out)
        text = "The control system shall be started."
        self.assertTrue(any(s.startswith("PASSIVE_RESPONSE") for s in ears.smells(text, ears.parse(text, RR))))
        text = "The control system shall " + " ".join(["word"] * 40) + "."
        self.assertTrue(any(s.startswith("LONG") for s in ears.smells(text)))

    def test_passive_irregular_participles(self):
        for verb in ("shown", "kept", "sent", "told", "held", "made", "put",
                     "set", "built", "found", "left", "run", "paid"):
            text = "The control system shall be %s to the pilot." % verb
            self.assertTrue(any(s.startswith("PASSIVE_RESPONSE") for s in
                                ears.smells(text, ears.parse(text, RR))), verb)
            text = "The control system shall not be %s to the pilot." % verb
            self.assertTrue(any(s.startswith("PASSIVE_RESPONSE") for s in
                                ears.smells(text, ears.parse(text, RR))), verb)

    def test_be_with_adjective_is_not_passive(self):
        for word in ("able to stop", "ready", "on", "safe", "read-only",
                     "set-up ready", "hidden-text free"):
            text = "The control system shall be %s." % word
            self.assertFalse(any(s.startswith("PASSIVE_RESPONSE") for s in
                                 ears.smells(text, ears.parse(text, RR))), word)

    def test_clean_line_has_no_smells(self):
        text = "The control system shall prevent engine overspeed."
        self.assertEqual(ears.smells(text, ears.parse(text, RR)), [])


if __name__ == "__main__":
    unittest.main()
