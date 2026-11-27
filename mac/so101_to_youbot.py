#!/usr/bin/env python3
"""
SO-101 líder (USB en el Mac) -> UDP -> youBot.

Lee el líder con LeRobot (grados), lo mapea al espacio articular del youBot
(rad) y manda un datagrama JSON a ~50 Hz. La seguridad (límites, rampa de
velocidad, timeout) vive en el youBot (youbot/youbot_udp_arm.py), no aquí.

Uso (conda env so101):
  python so101_to_youbot.py --port /dev/tty.usbmodem5B3E0891031 --host 192.168.50.3
  python so101_to_youbot.py --port ... --dry          # solo imprime, no envía

Al arrancar pide poner el SO-101 en la pose "vela" (brazo recto hacia arriba,
pinza mirando al frente) y presionar Enter: esa pose = vela del youBot.
"""
import argparse
import json
import math
import socket
import sys
import time

from lerobot.teleoperators.so_leader import SO101Leader, SO101LeaderConfig

SO_JOINTS = ["shoulder_pan", "shoulder_lift", "elbow_flex", "wrist_flex", "wrist_roll"]

# Pose "vela" del youBot (brazo recto hacia arriba), rad. arm_joint_1..5
YB_CANDLE = [2.9496, 1.13446, -2.54818, 1.78896, 2.9234]

# Signo por articulación: youBot = vela + SIGN * SCALE * (so101 - so101_vela).
# Probado el 19 nov 2026: todos +1.
SIGN = [1, 1, 1, 1, 1]

# Escala por articulación (1.0 = mismo ángulo). Si la muñeca (índice 3) vuelve
# a dar "exceeded i2t" en el youBot, bajar SCALE[3] a 0.6-0.7.
SCALE = [1.0, 1.0, 1.0, 1.0, 1.0]

GRIPPER_MAX_M = 0.011  # apertura por dedo del youBot (máx ~0.0115 m)


def read(leader):
    a = leader.get_action()
    q = [a[j + ".pos"] for j in SO_JOINTS]
    g = a["gripper.pos"]  # 0..100
    return q, g


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", required=True, help="puerto serie del líder")
    ap.add_argument("--id", default="so101_leader")
    ap.add_argument("--host", default="192.168.50.3", help="IP del youBot")
    ap.add_argument("--udp-port", type=int, default=5005)
    ap.add_argument("--hz", type=float, default=50.0)
    ap.add_argument("--dry", action="store_true", help="no envía, solo imprime")
    args = ap.parse_args()

    leader = SO101Leader(SO101LeaderConfig(port=args.port, id=args.id, use_degrees=True))
    leader.connect(calibrate=False)

    input("Pon el SO-101 en pose VELA (recto hacia arriba) y presiona Enter... ")
    q0, _ = read(leader)
    print("referencia SO-101 (deg):", ["%.1f" % v for v in q0])

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    dest = (args.host, args.udp_port)
    period = 1.0 / args.hz
    seq = 0
    t_next = time.monotonic()
    t_print = 0.0
    try:
        while True:
            q, g = read(leader)
            yb = [
                YB_CANDLE[i] + SIGN[i] * SCALE[i] * math.radians(q[i] - q0[i])
                for i in range(5)
            ]
            grip = max(0.0, min(100.0, g)) / 100.0 * GRIPPER_MAX_M
            msg = {"seq": seq, "t": time.time(), "q": yb, "grip": grip}
            if not args.dry:
                sock.sendto(json.dumps(msg).encode(), dest)
            seq += 1

            now = time.monotonic()
            if now - t_print > 0.2:
                t_print = now
                sys.stdout.write(
                    "\rSO(deg) " + " ".join("%7.1f" % v for v in q)
                    + " | YB(rad) " + " ".join("%6.3f" % v for v in yb)
                    + " | grip %.4f m   " % grip
                )
                sys.stdout.flush()

            t_next += period
            dt = t_next - time.monotonic()
            if dt > 0:
                time.sleep(dt)
            else:
                t_next = time.monotonic()
    except KeyboardInterrupt:
        print("\nfin")
    finally:
        leader.disconnect()


if __name__ == "__main__":
    main()
