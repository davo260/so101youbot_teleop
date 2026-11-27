# SO-101 → KUKA youBot: teleoperación del brazo

Un brazo líder **SO-101** (LeRobot, servos Feetech STS3215) mueve el brazo de 5 GDL y la pinza de un **KUKA youBot**. El líder va por USB a un Mac. El Mac manda los ángulos por UDP, por un cable Ethernet directo, a un nodo ROS que corre en el PC del youBot.

Funcionó con hardware el 19 nov 2026: las 5 articulaciones y la pinza siguen al líder, y no hubo que cambiar ningún signo.

![Arquitectura](docs/arquitectura.svg)

```
SO-101 líder ──USB──> Mac (LeRobot 0.4.4, grados)
                        │  UDP JSON a 50 Hz, cable directo 192.168.50.1 → .3
                        ▼
                   youBot: youbot_udp_arm.py (rospy, Python 2.7)
                        │  /arm_1/arm_controller/position_command
                        │  /arm_1/gripper_controller/position_command
                        ▼
                   youbot_driver ──EtherCAT──> brazo + pinza
```

## Por qué UDP y no ROS de punta a punta

- El youBot tiene Ubuntu 16.04 con ROS 1 Kinetic y Python 2.7.
- LeRobot necesita Python ≥ 3.10.
- No hay ROS en macOS, y `ros1_bridge` no existe para Kinetic.

Un datagrama JSON por ciclo evita instalar nada nuevo en ninguno de los dos lados.

## Estructura

| Ruta | Dónde corre | Qué hace |
|---|---|---|
| `mac/so101_to_youbot.py` | Mac, env conda `so101` | Lee el líder, mapea al espacio articular del youBot y envía por UDP |
| `youbot/youbot_udp_arm.py` | PC del youBot, ROS Kinetic | Recibe por UDP, aplica la seguridad y publica a los controladores |
| `docs/youbot.md` | — | Notas del youBot: red, driver, energía y errores conocidos |

## Mapeo

Las articulaciones van **1 a 1**:

| SO-101 | youBot |
|---|---|
| `shoulder_pan` | `arm_joint_1` |
| `shoulder_lift` | `arm_joint_2` |
| `elbow_flex` | `arm_joint_3` |
| `wrist_flex` | `arm_joint_4` |
| `wrist_roll` | `arm_joint_5` |
| `gripper` (0–100) | `gripper_finger_joint_l/r` (0–0.011 m por dedo) |

**Referencia común:** al arrancar, el SO-101 se pone en **vela** (recto hacia arriba) y se presiona Enter. Esa pose equivale a la vela del youBot (`[2.9496, 1.13446, -2.54818, 1.78896, 2.9234]` rad). Desde ahí:

```
q_youbot[i] = VELA[i] + SIGN[i] · SCALE[i] · rad(q_so101[i] − q_so101_vela[i])
```

`SIGN` y `SCALE` están al principio de `mac/so101_to_youbot.py`.

## Protocolo UDP

El Mac envía un datagrama al puerto 5005 del youBot, a 50 Hz:

```json
{"seq": 1234, "t": 1763580000.12, "q": [2.95, 1.13, -2.55, 1.79, 2.92], "grip": 0.0055}
```

- `seq`: contador. El youBot descarta paquetes viejos o desordenados.
- `t`: hora del Mac (s). Es informativa, no se usa para control.
- `q`: objetivo de `arm_joint_1..5` en rad, todavía sin recortar.
- `grip`: apertura por dedo, en m.

## Seguridad

Toda la seguridad está en el lado del youBot. El Mac solo propone ángulos.

- **Arranque:** el brazo va primero a la vela con rampa lenta, y solo ahí empieza a seguir al líder.
- **Límites articulares** del youBot, con 0.05 rad de margen. La muñeca (`arm_joint_4`) va recortada a 0.4–3.0 rad para que no empuje contra el tope; ver i2t abajo.
- **Velocidad:** rampa con máximo `--vmax` rad/s por articulación (por defecto 0.3).
- **Watchdog:** si pasan `--timeout` s sin paquetes (por defecto 0.3), el brazo se congela donde está.
- **Pinza:** se actualiza solo si cambia más de 1 mm, y máximo 2 veces por segundo.
- **No hay parada de emergencia rápida.** Para pararlo de verdad: Ctrl+C en el driver o desconectar la batería.

## Requisitos

**Mac**
- Conda env `so101` con Python 3.10: `pip install -r mac/requirements.txt`
- Líder calibrado con LeRobot (`id = so101_leader`).
- Adaptador USB-Ethernet con IP manual `192.168.50.1/24`.

**youBot**
- ROS Kinetic, `youbot_driver` y `youbot_driver_ros_interface` ya funcionando (ver `docs/youbot.md`).
- Perfil de red `192.168.50.3/24` en el puerto externo.
- **Batería en buen estado.** Hacer "motor on" solo con la fuente apaga el PC.

## Puesta en marcha

### 0. Red y copia del script

En el Mac:

```bash
ping 192.168.50.3
scp youbot/youbot_udp_arm.py youbot@192.168.50.3:~/
```

### 1. Prueba sin motores (no necesita batería)

```bash
# youBot, terminal 1
roscore
# youBot, terminal 2
python ~/youbot_udp_arm.py --dry
# Mac
conda activate so101
python mac/so101_to_youbot.py --port /dev/tty.usbmodem5B3E0891031 --host 192.168.50.3
```

Si al mover el líder cambian los números en la terminal del youBot, la red y el mapeo están bien.

### 2. Driver

Antes de lanzarlo: base sobre bloques, brazo plegado, unos 60 cm despejados alrededor y la mano lista en Ctrl+C. Haz "pc on", luego "motor on", y entra por SSH.

```bash
cat /sys/class/net/ens36/carrier       # tiene que dar 1
roslaunch youbot_driver_ros_interface youbot_driver.launch   # terminal 1: DEJARLA ABIERTA
```

Al arrancar, el brazo se calibra yendo a los topes. Se usa el launch **completo**, porque el de solo brazo se cae; a la base no se le manda nada.

```bash
rostopic echo /joint_states | grep -A2 arm_joint   # terminal 2: verificar
```

### 3. Teleoperación

Orden de arranque:

1. driver;
2. esperar a que termine la calibración;
3. `youbot_udp_arm.py`;
4. esperar a que diga "en VELA";
5. el script del Mac, con el SO-101 en vela.

```bash
# youBot, terminal 3: primero una articulación, despacio
python ~/youbot_udp_arm.py --joints 1 --vmax 0.2
# luego todas
python ~/youbot_udp_arm.py --vmax 0.5
```

Opciones de `youbot_udp_arm.py`: `--joints 1,2` (las demás se quedan en vela), `--vmax`, `--timeout`, `--hz` (por defecto 30), `--no-gripper` y `--dry`.

### Detener

| Acción | Efecto |
|---|---|
| Ctrl+C en `youbot_udp_arm.py` | El brazo se queda donde está |
| Se cae el Mac o el cable | Se congela a los 0.3 s |
| Ctrl+C en el driver o desconectar la batería | Parada real |

## Problemas conocidos

| Síntoma | Causa | Solución |
|---|---|---|
| `youbot_arm_only.launch` se cae (segfault) | `youBotHasBase=false` no funciona con este driver | Usar `youbot_driver.launch` completo |
| `youbot_udp_arm.py` se queda esperando `/joint_states` | El driver no está corriendo | Dejar abierta la terminal del `roslaunch` |
| `KeyError: arm_joint_1` al arrancar | `/joint_states` intercala mensajes de la base y del brazo | Ya corregido: el script espera un mensaje del brazo |
| `arm_joint_4 exceeded i2t` | Protección térmica: la muñeca empuja contra su tope o sostiene carga mucho rato | Esperar 1–2 min y relanzar el driver; si sigue, "motor off" y "motor on". Prevención: rango recortado de la muñeca y, si hace falta, `SCALE[3] = 0.6–0.7` en el Mac |
| El PC del youBot se apaga al hacer "motor on" | La fuente sola no aguanta el pico de arranque | Usar batería |

## Pendiente

- Parada de emergencia de verdad, en hardware o como botón con un servicio.
- Teleoperar la base, por ejemplo con un joystick o con el teclado del Mac.
- Probar de nuevo con hardware el recorte de rango de la muñeca (`LIM_LO[3]` y `LIM_HI[3]`).
