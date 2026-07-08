# BLE Scanner

周囲のBLEデバイス数を定期的に計測し、ブラウザから推移を確認できる小さな計測ツール。
Raspberry Pi + USB BLEドングルで動作する（bleakが対応するLinux / macOS / Windowsでも可）。

「この環境には実際どのくらいのBluetoothデバイスが存在するのか？」を知りたい、
という動機で作成。モバイルバッテリー + Raspberry Pi で持ち歩けば、
通勤電車・商業施設・オフィスなどの電波環境をそのまま記録できる。

<img align="center" width="959" height="960" alt="IMG_3272" src="https://github.com/user-attachments/assets/e53e7a0e-14ba-4abd-8738-ac88dd50d255" />

## 機能

- **定期スキャン**: アクティブスキャンを定期実行し、検出台数をSQLiteに記録
- **RSSI内訳**: 検出デバイスを電波強度で near / medium / far に分類
- **WebUI** (ポート8080):
  - 直近の検出台数・ピーク・RSSI内訳のダッシュボード
  - 検出台数の推移グラフ（SVG、1h / 3h / 12h切り替え、ホバーで詳細）
  - スキャン履歴の一覧表示（スクロールで過去を遡って読み込み）
  - **各行にメモを記入可能**（「ビックカメラ4F」「京浜東北線乗車」など、後から見返すときの文脈を残せる）
  - セッションリセット（データは保持したまま計測開始点だけ更新）

## アーキテクチャ

```
ble-scanner.service ──── main.py ── web.py     WebUI（常駐、Bluetoothに触らない）
                                       │
                                       ▼ 読み取り
                                  SQLite (WAL)
                                       ▲ 書き込み
                                       │
ble-survey.timer ─(5分毎)─ ble-survey.service ── survey.py   ワンショットスキャン
                            └ 実行前に bluetoothd を再起動
```

スキャンとWebUIは**別プロセス**に分離している：

- `main.py` — WebUIのみを提供する常駐サービス。Bluetoothに一切触れないため、スキャン側の問題で画面が見られなくなることがない
- `survey.py` — 1回スキャンして集計行を1行書き込み、終了するワンショットプロセス。systemdタイマーから定期起動される

> **なぜ常駐スキャンではなくワンショット定期実行なのか**
>
> 本ツールはRaspberry Pi 1 Model B+（ARMv6・RAM 512MB, 2014年）という非力なホストで開発した。
> 常駐プロセスによる連続スキャンでは、デバイス高密度環境（駅・売り場など数百台規模）で
> BlueZ/アダプタが黙って固まり、以後ずっと0台を報告し続ける事象が再現した。
> プロセス再起動では回復せず、bluetoothdの再起動が必要になる。
>
> そこで「実行前にbluetoothdを再起動 → 1回スキャン → 終了」のワンショット方式に落ち着いた。
> 毎回まっさらな状態から始まるので、固まっても次の実行で自動回復する。
> モダンなスペックのホストなら常駐スキャン（`scanner.py` の `scan_loop`）でも動くはずだが、
> スキャナの生死とWebUI・記録の閲覧が切り離されている構成自体は、
> バックエンドを強化した場合にもそのまま活きる。

## 必要なもの

- Raspberry Pi（RPi 1 B+で動作確認）+ Raspberry Pi OS (Bookworm)
- USB BLEドングル（Bluetooth 4.0以上）
- Python 3.11+ / bleak / aiohttp

## インストール

```bash
# ファイル転送
scp -r ble_scanner/ pi@raspberrypi.local:~/

# 依存ライブラリ
pip install -r requirements.txt --break-system-packages

# systemdユニットを登録（サービスファイル内の User / WorkingDirectory は環境に合わせて変更）
sudo cp ble-scanner.service ble-survey.service ble-survey.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now ble-scanner.service   # WebUI
sudo systemctl enable --now ble-survey.timer      # 定期スキャン
```

ブラウザで `http://raspberrypi.local:8080/` を開く。

### 動作確認

```bash
systemctl status ble-scanner ble-survey.timer
journalctl -u ble-survey -f     # スキャンのログ
```

`survey recorded: 72 (near 2 / med 25 / far 45)` のような行が5分ごとに出ていれば動いている。

## 設定

環境変数（またはsystemdユニットの `Environment=`）で変更できる。

| 環境変数 | デフォルト | 説明 |
|---|---|---|
| `BLE_SCAN_DURATION` | 30秒 | 1回のスキャン時間 |
| `BLE_DB_PATH` | `~/ble_scanner.db` | SQLiteファイルパス |

スキャンの実行間隔は `ble-survey.timer` の `OnUnitActiveSec`（デフォルト5分）で変更する。

## 計測上の注意

- **MAC Address Randomization**: スマートフォン等は約15分ごとにBLEアドバタイズ用MACアドレスを変更する。同一の物理デバイスが複数の「デバイス」として観測されるため、台数は物理台数の近似値であって正確な数ではない
- RSSIによる near / medium / far の分類は目安（環境・アンテナ・遮蔽物に大きく依存する）

## 詳細

内部仕様（DBスキーマ・API・ログ形式）は [SPEC.md](SPEC.md) を参照。
