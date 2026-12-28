"""A stage played: people get where they are told by the frame that is said, and the eye takes in what it is asked to."""
import json
import os
import tempfile
import unittest

import numpy

from stage.staging import Played

smith = {"look": {"hair": {"colour": "#403020"}}}
everyone = {"poses": [{"id": "stand"}, {"id": "points", "hands": {"right": {"toward": [1, 0, 0]}}}, {"id": "lies", "tips": 90}]}


class Staged(unittest.TestCase):
  def setUp(self):
    self.folder = tempfile.TemporaryDirectory()
    self.addCleanup(self.folder.cleanup)
    os.makedirs(os.path.join(self.folder.name, "people"))
    for name, value in (("smith", smith), ("jones", smith), ("everyone", everyone)):
      with open(os.path.join(self.folder.name, "people", f"{name}.json"), "w", encoding="utf-8") as file:
        json.dump(value, file)

  def played(self, **stage):
    return Played(self.folder.name, {"length": 48, **stage})

  def testOneWhoWalksIsThereByTheFrameAndHisStandingFootStays(self):
    played = self.played(people=[{"who": "smith", "stands": [0, 0], "faces": "right", "does": [{"at": 0}, {"at": 40, "to": [8, 0], "walks": True, "way": "slow"}]}])
    spots = [played.scene(frame)[1] for frame in range(0, 42, 2)]
    self.assertAlmostEqual(spots[0]["smith.feet"][0], 0)
    self.assertAlmostEqual(spots[-1]["smith.feet"][0], 8)
    ground = numpy.array([[each[f"smith.{side}Foot"][0] for side in ("left", "right")] for each in spots[1:-1]])
    self.assertGreater((numpy.abs(numpy.diff(ground, axis=0)).min(axis=1) < 0.12).mean(), 0.6)

  def testAFaceChangesFromTheEyesDownAndMixesWords(self):
    from stage.head import expression, faces, onItsWay
    half = expression({"rage": 0.5, "calm": 0.5, "trembles": 0.3})
    self.assertAlmostEqual(half["open"], (faces["rage"]["open"] + faces["calm"]["open"]) / 2)
    self.assertEqual(half["trembles"], 0.3)
    early = onItsWay("calm", "awe", 0.3)
    come = {part: (early[part] - faces["calm"][part]) / (faces["awe"][part] - faces["calm"][part]) for part in ("lid", "brow", "open")}
    self.assertGreater(come["lid"], come["brow"])
    self.assertGreater(come["brow"], 0)
    self.assertEqual(come["open"], 0)

  def testAHandTakesHoldOfSomebodyElse(self):
    played = self.played(people=[{"who": "smith", "stands": [0, 0], "faces": "jones", "does": [{"hands": {"right": "jones.chest"}}]}, {"who": "jones", "stands": [2.4, 0], "faces": "smith"}])
    spots = played.scene(0)[1]
    self.assertLess(numpy.linalg.norm(spots["smith.rightHand"] - spots["jones.chest"]), 0.45)

  def testADrawnBowStandsUprightInTheHandAndItsArrowFliesOnAlongItsLine(self):
    bow = {"what": "bow", "at": "smith.leftHand", "to": "smith.rightHand", "length": 6, "arrow": "#ff0000", "loosed": 10}
    played = self.played(people=[{"who": "smith", "faces": "right", "does": [{"hands": {"left": [3, 6, 0], "right": [0.5, 6, 0]}}]}], things=[bow])
    (drawn, spots), (loosed, _) = (played.scene(frame) for frame in (0, 12))
    hand, thing = spots["smith.leftHand"], max(int(owners[0]) for owners in drawn.owners)
    of = lambda solids, isArrow: numpy.concatenate([places for places, owners, colours in zip(solids.places, solids.owners, solids.colours) if owners[0] == thing and
      (colours[0].tolist() == [255, 0, 0]) == isArrow])
    stave = of(drawn, False)[:, 1] - hand[1]
    self.assertTrue(stave.max() > 2.5 and stave.min() < -2.5, (stave.min(), stave.max()))
    before, after = of(drawn, True), of(loosed, True)
    way = before[before[:, 0].argmax()] - before[before[:, 0].argmin()]
    gone = after[after[:, 0].argmax()] - before[before[:, 0].argmax()]
    self.assertGreater(numpy.linalg.norm(gone), 30)
    self.assertGreater(gone @ way / numpy.linalg.norm(gone) / numpy.linalg.norm(way), 0.999)

  def testTheEyeShowsHimFromHeadToWaistWhereverItStands(self):
    for side in ("front", "left 60", "his back", "behind"):
      played = self.played(people=[{"who": "smith"}], eye=[{"on": "smith", "shows": "waist", "side": side, "height": "knee"}])
      _, _, eye, spots = played.picture(0, 160, 90)
      head, hips, feet = (eye.seen(spots[f"smith.{name}"], 160, 90)[0] for name in ("head", "hips", "feet"))
      self.assertTrue(0 < head[1] < 30 and 45 < hips[1] < 110 and feet[1] > 90, (side, head, hips, feet))
      self.assertAlmostEqual(head[0], 80, delta=12)

  def testHisFrontIsWhereHisFaceIsWhicheverWayHeFaces(self):
    for faces in ("left", "right", "viewer", 40):
      for side, before in (("his front", True), ("his back", False)):
        _, _, eye, spots = self.played(people=[{"who": "smith", "faces": faces}], eye=[{"on": "smith", "shows": "waist", "side": side}]).picture(0, 160, 90)
        eyes, head = (eye.seen(spots[f"smith.{name}"], 160, 90)[0, 2] for name in ("eyes", "head"))
        self.assertEqual(eyes < head, before, (faces, side))

  def testTheEyeGoesToWhereTheFaceIsFreeAndSaysSo(self):
    before = {"who": "jones", "stands": [0, -1.6], "faces": "viewer"}
    played = self.played(people=[{"who": "smith", "faces": "viewer"}, before], eye=[{"on": "smith", "shows": "face", "side": "front", "height": "eye"}])
    picture, depths, eye, spots = played.picture(0, 160, 90)
    column, row, away = eye.seen(spots["smith.eyes"], 160, 90)[0]
    self.assertAlmostEqual(depths[int(row), int(column)], away, delta=0.25)
    self.assertRegex(played.told[0], "front would not show the face")
    moving = self.played(people=[{"who": "smith", "faces": "viewer"}, {**before, "does": [{"at": 0}, {"at": 47, "to": [6, -1.6], "way": "slow"}]}],
      eye=[{"on": "smith", "shows": "face", "side": "front", "height": "eye"}, {"at": 47, "shows": "eyes"}])
    moving.picture(0, 160, 90)
    self.assertEqual(moving.eyes[0].aside, moving.eyes[1].aside)
    self.assertNotEqual((moving.eyes[0].aside, moving.eyes[0].lifts), (0, 0))
    behind = self.played(people=[{"who": "smith", "faces": "viewer"}], eye=[{"on": "smith", "shows": "bust", "side": "right 170", "height": "eye"}])
    behind.picture(0, 160, 90)
    self.assertEqual(behind.told, [])

  def testALowEyeNeverStandsUnderHim(self):
    played = self.played(people=[{"who": "smith"}], eye=[{"on": "smith", "shows": "bust", "side": "front", "height": "ground"}])
    self.assertLess(numpy.degrees(numpy.arcsin(played.picture(0, 160, 90)[2].matrix[2][1])), 29)

  def testWhoStandsNearerLiesBeforeTheOther(self):
    played = self.played(people=[{"who": "smith", "stands": [0, 0]}, {"who": "jones", "stands": [0, 3]}], eye=[{"on": "smith", "shows": "whole", "side": "front"}])
    picture, depths, eye, spots = played.picture(0, 160, 90)
    column, row, away = eye.seen(spots["smith.chest"], 160, 90)[0]
    self.assertEqual(picture[int(row), int(column), 3], 255)
    self.assertLess(depths[int(row), int(column)], away + 0.1)
    self.assertTrue(numpy.isinf(depths[2, 2]))

  def testOneWhoBecomesAnotherIsHalfOfEachHalfWayAndWhollyTheOtherAtTheEnd(self):
    old = {"look": {"skin": "#808080", "hair": {"colour": "#e0e0e0", "length": 0.6}, "gaunt": 1, "cloak": {"colour": "#404040"}}, "volumes": {"neck": [[0, 0.1], [1, 0.1]]}}
    young = {"look": {"skin": "#c0a080", "hair": {"colour": "#402010", "length": 0.2}}, "volumes": {"neck": [[0, 0.3], [0.5, 0.2], [1, 0.3]]}}
    for name, value in (("old", old), ("young", young)):
      with open(os.path.join(self.folder.name, "people", f"{name}.json"), "w", encoding="utf-8") as file:
        json.dump(value, file)
    played = self.played(people=[{"who": "old", "becomes": [{"who": "young", "at": 0, "over": 1, "share": 0.5}, {"who": "young", "at": 10, "over": 20}]}])
    first, half, end = (played.personAt("old", frame) for frame in (0, 5, 40))
    self.assertEqual((first.look.skin, half.look.skin, end.look.skin), ("#808080", "#a09080", "#c0a080"))
    self.assertAlmostEqual(half.look.hair.length, 0.4)
    self.assertLess(int(half.look.hair.colour[1:3], 16), int(half.look.hair.tips[1:3], 16))
    self.assertEqual([tuple(round(value, 3) for value in row) for row in half.volumes.neck], [(0, 0.2), (0.5, 0.15), (1, 0.2)])
    self.assertEqual((first.look.cloak is None, end.look.cloak is None, end.look.hair.colour), (False, True, "#402010"))
    self.assertEqual(played.picture(20, 80, 45)[0].shape, (45, 80, 4))

  def testOneOnHisBackLiesOnTheGround(self):
    spots = self.played(people=[{"who": "smith", "does": [{"pose": "lies"}]}]).scene(0)[1]
    self.assertLess(spots["smith.head"][1], 1)
    self.assertLess(abs(spots["smith.head"][1] - spots["smith.hips"][1]), 0.6)


if __name__ == "__main__":
  unittest.main()
