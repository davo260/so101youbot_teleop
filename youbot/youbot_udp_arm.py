#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
Receptor UDP -> brazo del youBot (ROS Kinetic, Python 2.7).

Recibe {"seq","t","q":[5 rad],"grip": m} del Mac y publica
brics_actuator/JointPositions en /arm_1/arm_controller/position_command.

Requiere youbot_driver.launch (base + brazo) corriendo. El launch con
youBotHasBase=false se cae (segfault), así que se usa el completo y no se
le mandan comandos a la base.

Seguridad (aquí, no en el Mac):
  - Al arrancar lleva el brazo a VELA con rampa lenta y espera.
  - Límites articulares del youBot con margen.
  - Rampa de velocidad máxima por articulación (--vmax rad/s).
  - Si no llegan paquetes en --timeout s, congela el brazo donde está.
  - --joints elige qué articulaciones sigue; las demás se quedan en VELA.
  - Pinza: solo si cambia > 1 mm y máximo 2 Hz (la pinza del youBot es lenta).

Uso:
  python youbot_udp_arm.py --dry                 # sin driver: solo imprime lo que recibe
  python youbot_udp_arm.py --joints 1 --vmax 0.2 # una articulación, lento
  python youbot_udp_arm.py                       # las 5 + pinza
"""
import argparse
import json
import socket
import sys

import rospy
from brics_actuator.msg import JointPositions, JointValue
from sensor_msgs.msg import JointState

ARM = ["arm_joint_%d" % i for i in range(1, 6)]
FINGERS = ["gripper_finger_joint_l", "gripper_finger_joint_r"]

# Límites del youBot (rad) y margen
LIM_LO = [0.0100692, 0.0100692, -5.02655, 0.0221239, 0.110619]
LIM_HI = [5.84014, 2.61799, -0.015708, 3.4292, 5.64159]
# Muñeca (arm_joint_4): ~20 grados antes de cada tope, para no disparar
# "exceeded i2t" empujando contra el tope (visto el 19 nov 2026).
LIM_LO[3] = 0.4
LIM_HI[3] = 3.0
MARGIN = 0.05
CANDLE = [2.9496, 1.13446, -2.54818, 1.78896, 2.9234]
GRIP_MAX = 0.0115


def clamp(v, lo, hi):
    return lo if v < lo else hi if v > hi else v


def make_msg(names, vals, unit):
    m = JointPositions()
    now = rospy.Time.now()
    for n, v in zip(names, vals):
        jv = JointValue()
        jv.timeStamp = now
        jv.joint_uri = n
        jv.unit = unit
        jv.value = v
        m.positions.append(jv)
    return m


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=5005)
    ap.add_argument("--hz", type=float, default=30.0)
    ap.add_argument("--vmax", type=float, default=0.3, help="rad/s por articulación")
    ap.add_argument("--timeout", type=float, default=0.3)
    ap.add_argument("--joints", default="1,2,3,4,5", help="ej. 1  o  1,2")
    ap.add_argument("--no-gripper", action="store_true")
    ap.add_argument("--dry", action="store_true", help="no publica; no necesita driver")
    args = ap.parse_args(rospy.myargv()[1:])

    active = [int(x) - 1 for x in args.joints.split(",") if x.strip()]
    rospy.init_node("youbot_udp_arm")
    pub_arm = rospy.Publisher("/arm_1/arm_controller/position_command", JointPositions, queue_size=1)
    pub_grip = rospy.Publisher("/arm_1/gripper_controller/position_command", JointPositions, queue_size=1)

    # Posición inicial real
    if args.dry:
        cmd = list(CANDLE)
    else:
        rospy.loginfo("esperando /joint_states del driver...")
        # /joint_states mezcla mensajes de la base y del brazo: esperar uno del brazo
        t_end = rospy.get_time() + 10.0
        pos = {}
        while ARM[0] not in pos:
            left = t_end - rospy.get_time()
            if left <= 0:
                rospy.logfatal("no llegan joint_states del brazo: ¿driver corriendo?")
                return
            js = rospy.wait_for_message("/joint_states", JointState, timeout=left)
            pos = dict(zip(js.name, js.position))
        cmd = [pos[n] for n in ARM]
        rospy.loginfo("brazo en: %s", ["%.3f" % v for v in cmd])

    target = list(CANDLE)  # primero ir a VELA
    lo = [LIM_LO[i] + MARGIN for i in range(5)]
    hi = [LIM_HI[i] - MARGIN for i in range(5)]

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("0.0.0.0", args.port))
    sock.setblocking(False)

    rate = rospy.Rate(args.hz)
    dt = 1.0 / args.hz
    step = args.vmax * dt
    last_rx = None
    last_seq = -1
    teleop = False
    stale_warned = False
    last_grip = None
    last_grip_t = rospy.Time(0)

    rospy.loginfo("yendo a VELA a %.2f rad/s; activas: %s", args.vmax, [i + 1 for i in active])

    while not rospy.is_shutdown():
        now = rospy.get_time()

        # Vaciar el socket, quedarse con el más nuevo
        pkt = None
        while True:
            try:
                data, _ = sock.recvfrom(2048)
            except socket.error:
                break
            try:
                m = json.loads(data)
            except ValueError:
                continue
            if m.get("seq", 0) < last_seq and last_seq - m.get("seq", 0) < 1000:
                continue  # viejo / desordenado
            last_seq = m.get("seq", 0)
            pkt = m

        at_candle = all(abs(cmd[i] - CANDLE[i]) < 0.02 for i in range(5))
        if not teleop and at_candle:
            teleop = True
            rospy.loginfo("en VELA. Siguiendo al SO-101.")

        if pkt is not None:
            last_rx = now
            stale_warned = False
            if teleop:
                q = pkt["q"]
                for i in range(5):
                    target[i] = clamp(q[i], lo[i], hi[i]) if i in active else CANDLE[i]
        elif teleop and last_rx is not None and now - last_rx > args.timeout:
            target = list(cmd)  # congelar
            if not stale_warned:
                rospy.logwarn("sin paquetes > %.2f s: brazo congelado", args.timeout)
                stale_warned = True

        # Rampa de velocidad
        for i in range(5):
            d = target[i] - cmd[i]
            cmd[i] += clamp(d, -step, step)

        if args.dry:
            sys.stdout.write("\rcmd " + " ".join("%6.3f" % v for v in cmd)
                             + ("  TELEOP" if teleop else "  ->VELA") + "   ")
            sys.stdout.flush()
        else:
            pub_arm.publish(make_msg(ARM, cmd, "rad"))

        # Pinza: lenta y poco frecuente
        if teleop and pkt is not None and not args.no_gripper:
            g = clamp(float(pkt.get("grip", 0.0)), 0.0, GRIP_MAX)
            if (last_grip is None or abs(g - last_grip) > 0.001) and \
                    (rospy.Time.now() - last_grip_t).to_sec() > 0.5:
                if args.dry:
                    sys.stdout.write(" grip %.4f" % g)
                else:
                    pub_grip.publish(make_msg(FINGERS, [g, g], "m"))
                last_grip = g
                last_grip_t = rospy.Time.now()

        rate.sleep()


if __name__ == "__main__":
    main()
