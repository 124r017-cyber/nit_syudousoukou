import pygame
from pyftdi.i2c import I2cController
from time import sleep
import math
import sys
import os

# --- 定数定義 ---
SPEED = 80.0          # モーターの最大速度（%）
OMEGA_SCALE = 1.0     # 回転速度のスケール調整 (1.0に調整)
PWM_FREQ = 1000       # PWM周波数
DEAD_ZONE = 0.15      # コントローラーのデッドゾーン (少し広げて安定性を向上)

# PCA9685 レジスタアドレス
MODE1 = 0x00
PRESCALE = 0xFE
LED0_ON_L = 0x06

# モーターチャンネルのマッピング (左前, 右前, 左後, 右後)
MOTOR_CHANNELS = [
    (0, 1),  # モーター1 (左前)
    (2, 3),  # モーター2 (右前)
    (4, 5),  # モーター3 (左後)
    (6, 7),  # モーター4 (右後)
]

# --- ハードウェア制御クラスと関数 (変更なし) ---
class PCA9685:
    """PCA9685 I2C PWMコントローラを制御するクラス"""
    def __init__(self, i2c, address=0x40):
        self.i2c = i2c.get_port(address)
        self.reset()
        self.set_pwm_freq(PWM_FREQ)

    def reset(self):
        self.i2c.write_to(MODE1, bytes([0x00]))
        sleep(0.01)

    def set_pwm_freq(self, freq_hz):
        prescale_val = 25000000.0 / 4096.0 / float(freq_hz) - 1.0
        prescale = int(math.floor(prescale_val + 0.5))
        old_mode = self.i2c.read_from(MODE1, 1)[0]
        new_mode = (old_mode & 0x7F) | 0x10
        self.i2c.write_to(MODE1, bytes([new_mode]))
        self.i2c.write_to(PRESCALE, bytes([prescale]))
        self.i2c.write_to(MODE1, bytes([old_mode]))
        sleep(0.005)
        self.i2c.write_to(MODE1, bytes([old_mode | 0xa0]))
        print(f"PWM周波数設定: {freq_hz}Hz, プリスケーラ: {prescale}")

    def set_pwm(self, channel, on, off):
        reg = LED0_ON_L + 4 * channel
        data = [on & 0xFF, on >> 8, off & 0xFF, off >> 8]
        self.i2c.write_to(reg, bytes(data))

    def set_duty(self, channel, duty):
        duty = max(0, min(100, duty))
        if duty == 0:
            self.set_pwm(channel, 0, 4096)
        elif duty == 100:
            self.set_pwm(channel, 4096, 0)
        else:
            self.set_pwm(channel, 0, int(4095 * (duty / 100)))

def set_motor_speed(pca, motor_number, speed):
    """個別のモーター速度を制御 (-100から100)"""
    if not (1 <= motor_number <= len(MOTOR_CHANNELS)): return
    speed = max(-100, min(100, speed))
    ch_forward, ch_backward = MOTOR_CHANNELS[motor_number - 1]
    
    if speed > 0:
        pca.set_duty(ch_forward, speed)
        pca.set_duty(ch_backward, 0)
    elif speed < 0:
        pca.set_duty(ch_forward, 0)
        pca.set_duty(ch_backward, -speed)
    else:
        pca.set_duty(ch_forward, 0)
        pca.set_duty(ch_backward, 0)

# --- ベクトル制御ロジック (変更なし) ---
def calculate_and_set_motor_speeds(pca, vx, vy, omega):
    """Vx, Vy, ω のベクトルから各モーターの速度を計算し、制御する"""
    m1 = vx + vy + omega  # 左前
    m2 = vx - vy - omega  # 右前
    m3 = vx - vy + omega  # 左後
    m4 = vx + vy - omega  # 右後

    max_val = max(abs(m1), abs(2), abs(m3), abs(m4), 1.0)
    
    set_motor_speed(pca, 1, (m1 / max_val) * SPEED)
    set_motor_speed(pca, 2, (m2 / max_val) * SPEED)
    set_motor_speed(pca, 3, (m3 / max_val) * SPEED)
    set_motor_speed(pca, 4, (m4 / max_val) * SPEED)

# --- 状態表示関数 (変更なし) ---
def print_status(vx, vy, omega, l2, r2, pca_status):
    os.system('cls' if os.name == 'nt' else 'clear')
    print("--- メカナムコントローラー ---")
    print("Ctrl+Cで終了します。\n")

    def make_bar(value, length=20):
        scaled_val = int(value * (length / 2))
        bar = [' '] * length
        center = length // 2
        bar_char = '■'
        if scaled_val > 0:
            for i in range(center, min(center + scaled_val, length)): bar[i] = bar_char
        elif scaled_val < 0:
            for i in range(max(center + scaled_val, 0), center): bar[i] = bar_char
        return f"[{''.join(bar)}]"

    print(f"  前進 (Vx): {vx: >+6.2f} {make_bar(vx)}")
    print(f"  右進 (Vy): {vy: >+6.2f} {make_bar(vy)}")
    print(f"  回転 (ω): {omega: >+6.2f} {make_bar(omega / OMEGA_SCALE)}")
    print("-" * 35)
    print(f"  L2トリガー: {l2: >5.2f} {'[' + '■' * int(l2 * 10) + ' ' * (10 - int(l2 * 10)) + ']'}")
    print(f"  R2トリガー: {r2: >5.2f} {'[' + '■' * int(r2 * 10) + ' ' * (10 - int(r2 * 10)) + ']'}")
    print("\n" + ("モーター制御中..." if pca_status else "デモモード"))

# --- メイン実行ブロック ---
def main():
    pca = None
    try:
        i2c = I2cController()
        i2c.configure('ftdi://ftdi:232h/1')
        pca = PCA9685(i2c)
        print("モータードライバーの初期化完了。")
        sleep(1)
    except Exception as e:
        print(f"ハードウェアエラー: {e}\nデモモードで起動します。")
        sleep(2)

    try:
        pygame.init()
        joystick = pygame.joystick.Joystick(0)
        joystick.init()
        print(f"コントローラーを検出: {joystick.get_name()}")
        sleep(1)
    except pygame.error:
        print("コントローラーが検出できませんでした。")
        sys.exit()

    # ★★★ 自動キャリブレーション処理 ★★★
    print("キャリブレーションを開始します。コントローラーに触れないでください...")
    neutral_offsets = [0.0] * joystick.get_numaxes()
    calibration_samples = 50
    for _ in range(calibration_samples):
        pygame.event.get()
        for i in range(joystick.get_numaxes()):
            neutral_offsets[i] += joystick.get_axis(i)
        sleep(0.01)
    
    for i in range(len(neutral_offsets)):
        neutral_offsets[i] /= calibration_samples
    print("キャリブレーション完了。")
    sleep(1)
    # ★★★ ここまで ★★★

    try:
        while True:
            pygame.event.get()

            # ★★★ キャリブレーション値を適用 ★★★
            # スティック値を取得し、オフセットを引いて補正
            joy_lx = joystick.get_axis(0) - neutral_offsets[0]
            joy_ly = -(joystick.get_axis(1) - neutral_offsets[1]) # Y軸は反転

            # デッドゾーン処理
            vy = joy_lx if abs(joy_lx) > DEAD_ZONE else 0.0
            vx = joy_ly if abs(joy_ly) > DEAD_ZONE else 0.0

            # トリガー値を取得し、オフセットを引いて補正
            # 補正後の値が0未満なら0に、1を超えたら1に丸める
            l2_raw = joystick.get_axis(2) - neutral_offsets[2]
            r2_raw = joystick.get_axis(5) - neutral_offsets[5]

            # ニュートラルからの差分を正規化して 0.0～1.0 の範囲に変換
            l2_val = max(0.0, min(1.0, l2_raw / (2.0 - abs(neutral_offsets[2]))))
            r2_val = max(0.0, min(1.0, r2_raw / (2.0 - abs(neutral_offsets[5]))))

            # 回転速度ωを計算
            omega = (r2_val - l2_val) * OMEGA_SCALE
            # ★★★ ここまで ★★★

            print_status(vx, vy, omega, l2_val, r2_val, pca is not None)

            if pca:
                calculate_and_set_motor_speeds(pca, vx, vy, omega)
            
            sleep(0.02)

    except KeyboardInterrupt:
        print("\n\nプログラムが中断されました。")
    finally:
        print("終了処理中...")
        if pca:
            for i in range(1, 5): set_motor_speed(pca, i, 0)
            print("全てのモーターを停止しました。")
        pygame.quit()
        print("プログラムを終了します。")

if __name__ == '__main__':
    main()