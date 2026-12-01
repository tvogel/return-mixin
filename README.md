# PyADS Control Loop Service

This project provides a control loop service using PyADS and a web API for monitoring and adjusting PID parameters. The service runs as a Windows service and includes a web interface for diagnostics and PID parameter adjustments.

## Project Structure

- `web_api.py`: Flask web application for monitoring diagnostics and adjusting PID parameters.
- `service.py`: Windows service implementation to run the control loop and web API.
- `return_mixin.py`: Contains the control loop logic and PID parameter handling.
- `bwk_onoff.py`: Contains the control logic for enabling the BWK (gas heating) when the heat output of the PK (pellet heating) is too low.

## Installation

1. Clone the repository:
    ```sh
    git clone https://github.com/yourusername/pyads-trial.git
    cd pyads-trial
    ```

2. Install the required Python packages:
    ```sh
    pip install -r requirements.txt
    ```

3. Install the Windows service:
    ```sh
    python service.py install
    ```

4. Start the Windows service:
    ```sh
    python service.py start
    ```

If you encounter problems with `pythonservice.exe` starting up, in particular when using a `.venv`, try:

```sh
mklink /D lib .venv\lib
```
(see https://github.com/mhammond/pywin32/issues/1987#issuecomment-2676463879)

## Usage

### Web Interface

Access the web interface at `http://localhost:5000` to view diagnostics and adjust PID parameters.

### Return Mix-In

#### Diagnostics

The diagnostics table displays the following information:
- `dt`: Time difference between control loop iterations.
- `actual_value`: Current value read from the PLC.
- `error`: Difference between the actual value and the set point.
- `I_error`: Integrated error over time.
- `D_error`: Derivative of the error.
- `P`, `I`, `D`: Proportional, Integral, and Derivative components of the control output.
- `control_output`: Combined control output.
- `new_control_value`: New control value to be written to the PLC.

#### PID Parameters

Adjust the PID parameters (`Kp`, `Ki`, `Kd`) and the set point using the input fields.

### BWK On/Off Control

The `bwk_onoff` control logic enables the BWK (gas heating) when the heat output of the PK (pellet heating) is too low. The parameters for this control can be adjusted via the web interface.

#### Diagnostics

The diagnostics table displays updates of temperature monitoring and actions taken.

### Parameters

You can adjust the following parameters;
- Half-Life for exponential mean average
- Threshold temperature for activating the BWK
- Duration of activating the BWK

## MQTT

Diagnostics and parameters of all control modules are also published via MQTT
(`mqtt_publisher.py`), for logging and visualisation in MBPP:

- `glt/ctl/<module>/diag`: every control loop iteration, JSON, not retained
- `glt/ctl/<module>/params`: current parameters, JSON, retained; republished after every change and reconnect
- `glt/ctl/status`: `online` / `offline`, retained (Last Will)

`<module>` is the controller name of the web interface (`return-mixin`, `bwk-onoff`, `pk-onoff`, `bhkw-onoff`, `restart-wp-11`, `tww-11`, `feed-121517`).

Configuration in `.env`: `MQTT_USER` and `MQTT_PASSWORD` (as for Feed 12/15/17), optionally `MQTT_HOST` (default `mqtt.uferwerk.org`), `MQTT_PORT` (default `8883`), `MQTT_TLS` (default `true`), `MQTT_CTL_PREFIX` (default `glt/ctl`), `MQTT_CTL_CLIENT_ID` and `MQTT_CTL_ENABLED=false` to switch it off. The MQTT user needs write access to `glt/ctl/#`. Publishing errors never affect the control loops.

Tests: `python -m unittest tests.test_mqtt_publisher`

## Development

To run the application locally for development purposes:
1. Start the control loop:
    ```sh
    python web_api.py
    ```

2. Access the web interface at `http://localhost:5000`.

## Uninstallation

To uninstall the Windows service:
```sh
python service.py remove
```

## License

This project is licensed under the MIT License.

## PK state from MBPP

The PLC flags behind `PK.is_available()` do not show every time the pellet boiler stops heating (burnout, self-cleaning). `bwk_onoff.py` therefore also reads the HDG state (register 21, published by MBPP on `pk/view/dashboard/state`, retained) via MQTT (`pk_state.py`). While it is 6 (Ausbrennen) or 14 (Reinigung) and the checkbox "Solo during PK deep cleaning" (parameter `solo_during_pk_cleaning`, default on) is set, the BWK treats the PK like an unavailable one (solo mode, `pk_state` in the diagnostics), unless the PK was switched off on purpose (control `off`, e.g. by PK on/off): it may take priority again, so the BWK stays in top-up mode. While the state is unknown (no connection, no message yet), nothing changes.

Same broker and credentials as above; optionally `MQTT_PK_STATE_TOPIC`, `MQTT_PK_STATE_MAX_AGE_HOURS` (ignore an older state, default no limit). The MQTT user needs read access to `pk/view/dashboard/state`.

Tests: `python -m unittest tests.test_pk_state`

## PK shutdown for a pellet delivery

The pellet boiler must be switched off before pellets are delivered. The PK on/off page has a field "Shutdown at (pellet delivery)" (parameter `shutdown_at`, local time of the control computer, e.g. `2026-12-03T07:30`). Once that time has passed, PK on/off switches the PK release in the GLT (`PRG_WV.FB_Pelletkessel.BWS.iStellung`) off in every cycle (30 s), overriding the rest of its logic; like all of it, only while "Enable Control" is checked. Clearing the field puts the PK back into operation: from the next cycle on, the normal logic decides again. The time is kept in `pk_onoff_params.json`, so the shutdown survives a service restart. Diagnostics show `shutdown_at` while a time is set and `shutdown` while it is in force. While the shutdown is due and the PK is actually off, BWK on/off runs in solo mode (diagnostics `pk_shutdown`), so the BWK heats alone during the delivery; it reads the time directly from the PK on/off module in the same service.

Tests: `python -m unittest tests.test_pk_shutdown`
