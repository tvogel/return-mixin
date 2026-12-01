#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import pyads
import datetime
import time
import control
from bwk import BWK
from pk import PK
import pk_state
from pk_onoff import pk_onoff
from pk_shutdown import pk_shut_down
from base_control_module import BaseControlModule
from distribution import any_consumer_on
from buffer_tank import BufferTank

actual_value_name = 'PRG_HE.FB_Haus_28_42_12_17_15_VL_Temp.fOut'

class EMA:
  def __init__(self, decay_factor):
    self.decay_factor = decay_factor
    self.last = None

  def update(self, value, dt):
    if self.last is None:
      self.last = value
      return self.last
    last_weight = self.decay_factor ** dt
    self.last = last_weight * self.last + (1 - last_weight) * value
    return self.last

class BwkOnOff(BaseControlModule):
  def __init__(self):
    super().__init__(
      plc_ams_net_id='192.168.35.21.1.1',
      plc_ams_port=pyads.PORT_TC3PLC1,
      param_filename='bwk_onoff_params.json'
    )
    self.buffer_tank = BufferTank(self.plc, 64, 58)
    self.threshold = 60 # degrees
    self.auto_duration_minutes = 10
    self.solo_during_pk_cleaning = True

    self.last_update_dt = None
    self.value_ema = EMA(0.5 ** (1/60))  # 50% per minute
    self.auto_off_dt = None
    self.pk_state = pk_state.get()

  def _set_module_parameters(self, params):
    self.value_ema.decay_factor = params.get('decay_factor', self.value_ema.decay_factor)
    self.threshold = params.get('threshold', self.threshold)
    self.auto_duration_minutes = params.get('auto_duration_minutes', self.auto_duration_minutes)
    self.solo_during_pk_cleaning = bool(params.get('solo_during_pk_cleaning', self.solo_during_pk_cleaning))
    self.buffer_tank.set_parameters(params.get('buffer_tank', self.buffer_tank.parameters()))

  def _get_module_parameters(self):
    return {
      'decay_factor': self.value_ema.decay_factor,
      'threshold': self.threshold,
      'auto_duration_minutes': self.auto_duration_minutes,
      'solo_during_pk_cleaning': self.solo_during_pk_cleaning,
      'buffer_tank': self.buffer_tank.parameters()
    }

  def _control_action(self, now):
    actual_value = self.plc.read_by_name(actual_value_name)
    bwk = BWK(self.plc)
    bwk.read()
    pk = PK(self.plc)
    pk.read()

    dt = (now - self.last_update_dt).total_seconds() if self.last_update_dt else None
    self.last_update_dt = now

    self.buffer_tank.update(dt)

    # The boiler delivers no heat while it burns out or cleans itself, which the
    # PLC flags do not show: treat it like an unavailable PK. Not if the PK was
    # switched off on purpose (PK on/off), then it takes priority again later.
    pk_not_heating = self.solo_during_pk_cleaning \
        and self.pk_state is not None and self.pk_state.is_unexpectedly_not_heating(pk.control)

    # Pellet delivery: while PK on/off holds the PK off, the BWK heats alone.
    pk_shutdown = pk_shut_down(pk_onoff.shutdown, pk.control, now)

    if not pk.is_available() or pk_not_heating or pk_shutdown:
      # solo mode
      diagnostics = {
        'mode': 'solo',
        'bwk': bwk.diagnostics(),
        'buffer_tank': self.buffer_tank.diagnostics()
      }
      if pk_not_heating:
        diagnostics['pk_state'] = self.pk_state.state()
      if pk_shutdown:
        diagnostics['pk_shutdown'] = pk_onoff.shutdown.at_str()

      if (control_bwk := self.buffer_tank.get_control()) is not None and control_bwk != bwk.control:
        diagnostics['control_bwk'] = control.control_str(control_bwk)
        bwk.set_control(control_bwk)
        return diagnostics
      diagnostics['idle'] = True
      return diagnostics

    # top-up mode
    consumption = any_consumer_on(self.plc)

    if consumption or dt is None:
      self.value_ema.update(actual_value, dt)

    diagnostics = {
      'mode': 'top-up',
      'value': round(actual_value, 2),
      'value_ema': round(self.value_ema.last, 2),
      'buffer_ema': round(self.buffer_tank.on_value_ema.last, 2),
      'bwk': bwk.diagnostics(),
      'consumption': consumption,
    }

    if self.auto_off_dt:
      diagnostics['auto_off'] = self.auto_off_dt.replace(microsecond=0).isoformat()

    if self.buffer_tank.on_value_ema.last < self.threshold \
        and consumption \
        and self.value_ema.last < self.threshold:
      bwk.set_control(control.ON)
      diagnostics['control_bwk'] = 'on'
      self.auto_off_dt = now + datetime.timedelta(minutes=self.auto_duration_minutes)
      diagnostics['auto_off'] = self.auto_off_dt.replace(microsecond=0).isoformat()
      return diagnostics

    if bwk.control == control.OFF:
      if self.auto_off_dt is not None:
        self.auto_off_dt = None
        diagnostics['auto_off'] = 'superceded'
        return diagnostics

    if bwk.control != control.OFF:
      if self.auto_off_dt is None:
        self.auto_off_dt = now + datetime.timedelta(minutes=self.auto_duration_minutes)
        diagnostics['auto_off'] = self.auto_off_dt.replace(microsecond=0).isoformat()
        return diagnostics
      if now >= self.auto_off_dt:
        self.auto_off_dt = None
        diagnostics['auto_off'] = 'expired'
        diagnostics['pk'] = pk.diagnostics()
        # if not pk.is_available():
        #   diagnostics['control_bwk'] = 'ignored (PK not available)'
        #   return diagnostics
        bwk.set_control(control.OFF)
        diagnostics['control_bwk'] = 'off'
        return diagnostics

    diagnostics['idle'] = True
    return diagnostics

bwk_onoff = BwkOnOff()

def main(stop_requested):
  bwk_onoff.enabled = True
  while not stop_requested():
    diagnostics = bwk_onoff.control_loop()
    print(diagnostics.pop('timestamp'), end=' ')
    print(diagnostics, flush=True)

    try:
      time.sleep(5)
    except:
      break
  return 0

bwk_onoff.load_parameters()

if __name__ == '__main__':
  exit(main(lambda: False))


