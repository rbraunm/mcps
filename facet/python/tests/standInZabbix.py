class StandInZabbix:
  """Answers API methods from canned handlers and records every call."""

  def __init__(self, **handlers):
    self.handlers = handlers
    self.calls = []

  def call(self, method, parameters):
    self.calls.append((method, parameters))
    return self.handlers[method.replace(".", "_")](parameters)

  def methods(self):
    return [method for method, parameters in self.calls]
