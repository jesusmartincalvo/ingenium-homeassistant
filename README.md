# Ingenium para Home Assistant — con termostatos AUCORE y detectores de presencia

> **Fork no oficial** de [ingenium-SL/ingenium-homeassistant](https://github.com/ingenium-SL/ingenium-homeassistant) (v1.0.2).
> Añade soporte para los **termostatos de las unidades de clima `COD_UNIT_AUCORE` (tipo 49)**, que la integración oficial descarta.
> Petición al fabricante: [ingenium-SL/ingenium-homeassistant#1](https://github.com/ingenium-SL/ingenium-homeassistant/issues/1).

## ¿Me sirve?

Si con la integración oficial ves persianas y luces en Home Assistant pero **no los termostatos**, aunque en la app *Ingenium by Comelit* sí aparecen, probablemente tienes unidades de tipo 49. Para comprobarlo, abre en el navegador `http://<IP-de-tu-pasarela>:8000/Instal.dat`: el archivo tiene bloques de 8 líneas y, si la séptima línea de algún bloque es `49`, ese termostato es de este tipo.

## Instalación (HACS)

1. Si tienes instalada la integración **Ingenium** oficial, quítala primero: en HACS, *Ingenium* → ⋮ → *Eliminar*. Tu configuración se conserva.
2. En HACS, ⋮ → **Repositorios personalizados** → añade `https://github.com/jesusmartincalvo/ingenium-homeassistant`, categoría **Integración**.
3. Busca **Ingenium (con termostatos AUCORE)**, descárgalo y **reinicia Home Assistant**.
4. Si no la tenías configurada: *Ajustes → Dispositivos y servicios → Añadir integración → Ingenium* e introduce la IP local de tu pasarela.

Cada zona aparece como una entidad `climate` llamada **Termostato \<zona\>**. Tras reiniciar tardan hasta **~3 minutos** en dejar de salir como "no disponible": es lo que tarda la pasarela en consultar todas las zonas.

## Qué hace

| Acción | Soportado |
|---|---|
| Temperatura actual y consigna | ✅ |
| Cambiar la consigna (pasos de 0,5 °C) | ✅ limitada a **17–26 °C** |
| Encender / apagar | ✅ |
| Modo calor / frío | ✅ |

Los cambios hechos desde la app o desde la pared se ven en Home Assistant con hasta ~3 minutos de retraso. Las órdenes desde Home Assistant llegan al momento.

## Detectores de presencia (escenas `ON` / `OFF`)

Si tu pasarela tiene escenas llamadas **`ON`** y **`OFF`** que activan detectores, aparece un interruptor **Detectores de presencia**.

> **Comprobado en una sola casa.** Lo básico para activar y desactivar los detectores está incluido, pero según cómo esté conectado el detector de presencia en tu instalación puede que haya que ajustarlo. Si no te funciona, abre un issue con lo que ves. Puedes ver tus escenas en `http://<IP-de-tu-pasarela>:8000/Escenas.h`.

| Acción | Soportado |
|---|---|
| Activar (con el retardo que tenga la escena `ON`) | ✅ |
| Desactivar | ✅ |
| Ver si están activos, también si lo cambias desde la app | ✅ |
| Saber qué detector ha saltado | ✅ un `binary_sensor` de movimiento por cada dirección de la escena `ON` |

Cómo funciona, observado en una sola instalación: la pasarela ejecuta la escena número N cuando se escribe en la dirección **253**, registro **100**, el valor **N** (su posición en `Escenas.h`). Si hay dos escenas con el mismo nombre, no se crea nada. El número de `ON` y `OFF` y las direcciones de los detectores se leen de tu propio `Escenas.h`, así que no se ejecuta ninguna escena con otro nombre.

Además, por cada dirección de detector de la escena `ON` se crea un sensor binario de movimiento (**`Detector de presencia <dirección>`**, clase `motion`) que escucha el registro **2** (`1` = movimiento / `0` = despejado). Cuando salta, el detector envía la alerta a la pasarela (`dirección -> 253`, registro **10**), que se cruza con `/Alarmas.dat` (si existe en la pasarela) para rellenar los atributos `alarm_id` y `alarm_name` de la entidad; así puedes identificar qué estancia corresponde a cada dirección y renombrarla o asignarle área en Home Assistant. Detalle en [`presence.py`](custom_components/ingenium/presence.py) y [`binary_sensor.py`](custom_components/ingenium/binary_sensor.py).

**Limitaciones reales comprobadas:**
- Con el interruptor desactivado (`OFF`), los detectores no emiten tráfico de movimiento en el bus.
- Mientras están armados —tanto con la escena `ON` como armando un detector concreto con escritura directa en el registro `1 = 1`—, cualquier detección dispara también la notificación nativa de Ingenium (no existe un modo «silencioso» para usar los detectores en automatizaciones cotidianas sin avisos de alarma).
- Si la escena `ON` no confirma la activación en 45 s, el estado pasa a desconocido. Al pasar a `OFF`, todos los sensores de movimiento vuelven a `off`. Tras reiniciar Home Assistant se muestra el último estado conocido del interruptor hasta que la pasarela informe de un cambio.

**Cuidado:** no lo expongas a asistentes de voz ni lo desactives con automatizaciones.

La opción de **intrusión** de la app (escenas `ActivaIntrusion` / `DesactivaIntrusion`) no está incluida: en la casa donde se probó la app la intenta armar, pero el módulo no responde, y parece una función que requiere hardware adicional de Ingenium.

> La versión `v1.0.2-aucore.2` asumía que las escenas 2 y 3 eran siempre las de la alarma. **No la uses:** actualiza a esta. Si la tenías instalada, borra la entidad antigua **Alarma intrusión** (quedará como no disponible) en *Ajustes → Entidades*.

## Estado y límites conocidos

- **Ya soportado en `v1.0.2-aucore.4`:** detección individual por `binary_sensor` (`reg 2 = 1/0`) e identificación automática de nombre desde `/Alarmas.dat` vía `alarm_id` / `alarm_name`.
- **Confirmado no silencioso:** armar un detector individual directo (`reg 1 = 1`) también dispara avisos nativos de Ingenium; queda fuera del interruptor estándar porque desincroniza el estado respecto a `ON` / `OFF`.

## Avisos importantes

- **Validado en una sola instalación.** El mapa de registros se obtuvo observando el bus mientras se usaba la app oficial; está documentado en [`aucore.py`](custom_components/ingenium/aucore.py). Otra instalación podría numerar las zonas de otra forma.
- **La temperatura actual se calcula con una fórmula aproximada** (0,4 °C por paso). Coincide con la app entre 20 y 23 °C; fuera de ese rango podría desviarse algo.
- **Prueba primero con una sola zona** y compara con la app antes de crear automatizaciones.
- Sin garantía (licencia Apache-2.0). No es un producto de Ingenium ni de Comelit.

¿Te funciona o no? Abre un [issue](https://github.com/jesusmartincalvo/ingenium-homeassistant/issues) con lo que ves en la app y en Home Assistant (sin contraseñas ni IPs públicas).

---

## Original README (upstream)

# Ingenium Home Assistant Integration

[![hacs_badge](https://img.shields.io/badge/HACS-Default-blue.svg)](https://github.com/hacs/integration)
[![License](https://img.shields.io/github/license/ingenium-SL/ingenium-homeassistant)](LICENSE)
[![GitHub release](https://img.shields.io/github/release/ingenium-SL/ingenium-homeassistant)](https://github.com/ingenium-SL/ingenium-homeassistant/releases)

Custom Home Assistant integration for **Ingenium** home automation systems.  
Connects locally via the Ingenium ETH/IP gateway using the local network IP address.

---

## Supported Devices

| Platform | Description |
|----------|-------------|
| `switch` | On/off switches and relays |
| `light`  | Dimmable and binary lights |
| `cover`  | Blinds and shutters |
| `climate`| Thermostat and HVAC zones |
| `sensor` | Temperature, humidity and other sensors |

---

## Requirements

- Home Assistant 2023.1 or later
- An **Ingenium ETH/IP gateway** connected to your local network
- The gateway must be reachable from the Home Assistant host

---

## Installation via HACS

1. Open **HACS** in Home Assistant
2. Search for **Ingenium** and select it
3. Click **Download**
4. Restart Home Assistant

---

## Manual Installation

1. Download or clone this repository
2. Copy the `custom_components/ingenium/` folder into your HA `config/custom_components/` directory
3. Restart Home Assistant

---

## Configuration

After installation, add the integration from **Settings → Devices & Services → Add Integration → Ingenium**.

| Field | Description |
|-------|-------------|
| **IP Address / Hostname** | The local IP address (or hostname) of your Ingenium ETH/IP gateway (e.g. `192.168.1.100`) |

The integration connects directly to the gateway on your local network. No cloud account or internet access is required.

---

## Troubleshooting

- Make sure the Ingenium gateway is powered on and reachable from the Home Assistant host (`ping <gateway-ip>`).
- If entities do not appear after setup, check the HA logs for errors from the `ingenium` integration.
- After changing the gateway IP, remove and re-add the integration.

---

## License

[Apache 2.0](LICENSE) © Ingenium SL
