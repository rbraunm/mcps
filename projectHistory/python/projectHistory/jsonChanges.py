"""What differs between two states of a JSON file, told by place, and one change carried over to a later state. Members
of an object are known by their name; members of a list by one of their fields, or by what a function of the project calls
them, where every member has it and no two share it, and otherwise the list is one value."""

import operator

missing = object()


class Overlap(Exception):
  """The places where a change and later work both changed the file."""

  def __init__(self, places):
    super().__init__(", ".join(place or "the whole of it" for place in places))
    self.places = places


def identityOf(lists, identityFields):
  """The function that names each member, or None."""
  if not all(isinstance(member, dict) for members in lists for member in members):
    return None
  for field in identityFields:
    nameOf = field if callable(field) else operator.methodcaller("get", field)
    names = [[nameOf(member) for member in members] for members in lists]
    if all(isinstance(name, (str, int, float)) for given in names for name in given) and all(len(set(given)) == len(given) for given in names):
      return nameOf
  return None


def membersOf(values, identityFields):
  """The values as ordered mappings, and how to put one back together; None when they are single values."""
  present = [value for value in values if value is not missing]
  if all(isinstance(value, dict) for value in present):
    return [{} if value is missing else value for value in values], lambda members: members
  if all(isinstance(value, list) for value in present):
    nameOf = identityOf(present, identityFields)
    if nameOf is not None:
      return ([{} if value is missing else {nameOf(member): member for member in value} for value in values],
        lambda members: list(members.values()))
  return None


def placeOf(place, name):
  return f"{place}.{name}" if place else str(name)


def differences(before, after, identityFields, place=""):
  """Every place that differs, as (place, before, after), with missing for what is not there."""
  if before is not missing and after is not missing:
    if before == after:
      return []
    parts = membersOf([before, after], identityFields)
    if parts:
      old, new = parts[0]
      found = [difference for name in [*old, *(name for name in new if name not in old)] for difference in
        differences(old.get(name, missing), new.get(name, missing), identityFields, placeOf(place, name))]
      return found or [(placeOf(place, "order"), list(old), list(new))]
  return [(place, before, after)]


def orderOf(changed, current, base, place, overlaps):
  """The names of the current state in their order, with those the change brings back set after their neighbours."""
  shared = [name for name in base if name in changed and name in current]
  changedOrder = [name for name in changed if name in shared]
  currentOrder = [name for name in current if name in shared]
  leading, other = (current, changed)
  if changedOrder != shared:
    if currentOrder != shared:
      overlaps.append(placeOf(place, "order"))
    leading, other = (changed, current)
  order, previous = list(leading), None
  for name in other:
    if name not in leading:
      order.insert(order.index(previous) + 1 if previous is not None else 0, name)
    previous = name
  return order


def carried(base, changed, current, identityFields):
  """The change from base to changed, made to current instead. Raises Overlap where current changed too."""
  overlaps = []

  def merge(old, new, now, place):
    if new is now or (new is not missing and now is not missing and new == now):
      return now
    if old is now or (old is not missing and now is not missing and old == now):
      return new
    if old is new or (old is not missing and new is not missing and old == new):
      return now
    parts = None if missing in (old, new, now) else membersOf([old, new, now], identityFields)
    if parts is None:
      overlaps.append(place)
      return now
    (oldMembers, newMembers, nowMembers), together = parts
    merged = {}
    for name in orderOf(newMembers, nowMembers, oldMembers, place, overlaps):
      value = merge(oldMembers.get(name, missing), newMembers.get(name, missing), nowMembers.get(name, missing),
        placeOf(place, name))
      if value is not missing:
        merged[name] = value
    return together(merged)

  result = merge(base, changed, current, "")
  if overlaps:
    raise Overlap(overlaps)
  return result
