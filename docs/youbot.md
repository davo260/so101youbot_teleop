# Notas del KUKA youBot

Así está la unidad con la que se probó. El manual de 2015 (Ubuntu 12.04 / ROS Hydro) ya no corresponde a esta máquina.

## Sistema

- Ubuntu 16.04 (Xenial) con ROS Kinetic en `/opt/ros/kinetic`. El usuario y el hostname son `youbot`.
- PC Advantech con dos puertos:
  - `enp0s25`: puerto externo, el que va al Mac o a la red.
  - `ens36`: EtherCAT interno, hacia los motores. Su `carrier` vale 0 con los motores apagados y 1 después de "motor on".

## Red

Se configura con NetworkManager en `enp0s25`.

| Perfil | Configuración | Uso |
|---|---|---|
| `Auto Ethernet` | DHCP, prioridad 20, `dhcp-timeout 15` | Conectado a la pared |
| `so101-direct` | Manual `192.168.50.3/24`, `never-default`, prioridad 10 | Cable directo al Mac (`192.168.50.1`) |

Si falla el DHCP, el perfil directo entra solo en unos 15–45 s.

## Driver

- Config: `$(rospack find youbot_driver)/config`. Hay que poner `EthernetDevice = ens36` en `youbot-ethercat.cfg`, en todas las copias del paquete que existan.
- El nodo `youbot_driver_ros_interface` necesita `cap_net_raw+ep` para abrir EtherCAT sin root:
  ```bash
  sudo setcap cap_net_raw+ep <ruta>/youbot_driver_ros_interface
  ```
  Si se recompila, **hay que repetir el setcap**. Las bibliotecas del driver van registradas en `/etc/ld.so.conf.d/`, seguido de `ldconfig`.
- `youbot-manipulator.cfg` tiene `DoCalibration = true`: al arrancar, el brazo va a los topes.
- Se usa `youbot_driver.launch` (base + brazo, 50 Hz). La variante con `youBotHasBase=false` se cae con segfault.

## Botón y display

Mientras se mantiene presionado, el botón recorre las opciones. Se ejecuta la que esté en pantalla **al soltarlo**: "pc on", "motor on" o "motor off".

## Energía

- Fuente de 24 V / 8.3 A (~200 W). No aguanta el pico de arranque de los drivers: hacer "motor on" sin batería apaga el PC.
- Batería: Jauch J110, 2 × 12 V 5 Ah de plomo en serie, con conector Neutrik XLR de 4 pines. Desconectarla cuando no se use.
- `24VDC VOUT` en el panel es una **salida**. No cargar la batería por ahí.

## Primer arranque con el brazo

1. Base sobre bloques, brazo plegado y unos 60 cm despejados alrededor.
2. "pc on" → SSH → "motor on".
3. `cat /sys/class/net/ens36/carrier` tiene que dar `1`.
4. `roslaunch youbot_driver_ros_interface youbot_driver.launch`. En el log tiene que aparecer el número de esclavos EtherCAT, no "No EtherCAT slaves".
5. `rostopic echo /joint_states | grep -A2 arm_joint`.
