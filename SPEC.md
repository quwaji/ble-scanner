# BLE Scanner - 仕様書

## 概要

USB BLEドングルで周囲のBLEデバイスを定期的にアクティブスキャンし、
検出台数とRSSI内訳（near / medium / far）をSQLiteに記録する計測ツール。
aiohttp製WebUIでブラウザから推移の確認とメモの記入ができる。

全体像・設計経緯は [README.md](README.md) を参照。

## 対象環境

- ハードウェア: Raspberry Pi 1 Model B+ (ARMv6, 512MB) / macOS / Windows 10+
- OS: Raspberry Pi OS (Bookworm)
- BLE: USB BLEドングル (Bluetooth 4.0以上)
- Python: 3.11+
- 依存ライブラリ: bleak, aiohttp

## ディレクトリ構成

```
ble_scanner/
├── README.md            # 概要・設計経緯・インストール手順
├── SPEC.md              # この仕様書
├── main.py              # WebUIのエントリポイント（スキャンはしない）
├── survey.py            # ワンショットスキャンのエントリポイント
├── scanner.py           # スキャン処理（_run_burst / scan_loop）
├── db.py                # SQLite操作
├── config.py            # 設定値
├── web.py               # WebUI (aiohttp, port 8080)
├── ble-scanner.service  # WebUI常駐サービス
├── ble-survey.service   # ワンショットスキャン（oneshot）
└── ble-survey.timer     # スキャンの定期起動（デフォルト5分毎）
```

## プロセス構成

役割ごとに独立した2系統のプロセスで動作する。

| プロセス | 起動方法 | 役割 |
|---|---|---|
| `main.py` | `ble-scanner.service`（常駐） | WebUI提供のみ。Bluetoothに触らない |
| `survey.py` | `ble-survey.timer` → `ble-survey.service`（oneshot） | 1回スキャン → 集計1行を記録 → 終了 |

`ble-survey.service` は実行前に `rfkill unblock bluetooth` と **bluetoothdの再起動** を行う。
高密度環境でアダプタが固まってもプロセス再起動では回復せず、bluetoothdの再起動が
必要なため、毎回クリーンな状態から始めることで自動回復させている。

両プロセスは同一のSQLiteファイルを読み書きするため、WALモード + busy_timeout(5s) を
設定している（`db.connect()`）。

### スキャン動作

- アクティブスキャンを `SCAN_DURATION`（デフォルト30秒）実行
- 期間中のコールバックをMACごとに集約し、最良RSSIを採用
- RSSIが `None` または `-127 dBm`（BlueZの「RSSI無し」センチネル）は除外
- 検出台数とRSSI内訳を `scan_sessions` に1行で記録（デバイス単位の行は残さない）
- `scanner.py` の `scan_loop()` は常駐モード用の実装（現構成では未使用。
  WebUIと同一プロセスでスキャンを回す場合に `main.py` から呼び出す）

## データベース (SQLite)

### scan_sessions テーブル（現在のメイン記録先）

スキャン1回ごとの集計。WebUIの全表示はこのテーブルに基づく。

| カラム | 型 | 説明 |
|---|---|---|
| id | INTEGER PRIMARY KEY | 自動採番 |
| timestamp | TEXT | スキャン実行日時 (ISO8601, UTC) |
| device_count | INTEGER | 検出台数 |
| near | INTEGER | RSSI > -60 dBm の台数 |
| medium | INTEGER | -60 〜 -80 dBm の台数 |
| far | INTEGER | ≤ -80 dBm の台数 |
| note | TEXT | ユーザーが記入するメモ（WebUIから編集） |

### app_state テーブル

アプリケーション状態のKey-Valueストア。

| key | value |
|---|---|
| session_start | 計測開始日時 (ISO8601)。リセット操作で更新される |

### devices / scan_events テーブル（レガシー）

デバイス単位の集約・生イベントを記録するテーブル。常駐モード（`record_window()`）
時代の記録先で、現在のワンショット集計モードでは書き込まれない。
過去データの保持とスキーマ互換のため残している。

## RSSI 距離感

| RSSI | ラベル | 目安 |
|---|---|---|
| > -60 dBm | near | 数m以内 |
| -60 〜 -80 dBm | medium | 数m〜10m程度 |
| < -80 dBm | far | 10m以上 |

分類は目安であり、環境・アンテナ・遮蔽物に大きく依存する。

## ログ仕様

標準出力 (stdout) に出力し、systemd経由でjournaldに収集される。

```
# survey.py（ワンショット）
2026-01-01T12:34:56 INFO survey recorded: 72 (near 2 / med 25 / far 45)

# main.py（WebUI）
2026-01-01T12:34:56 INFO Web UI ready: http://raspberrypi.local:8080/
```

```bash
journalctl -u ble-survey -f    # スキャンのログ
journalctl -u ble-scanner -f   # WebUIのログ
```

> **注意: MAC Address Randomization について**
> スマートフォン等は約15分ごとにBLEアドバタイズ用のMACアドレスをランダムに変更する
> （Resolvable Private Address）。同一の物理デバイスが別MACとして観測されるため、
> 検出台数は物理台数の近似値。固定MACのデバイス（センサー類・ビーコン等）は影響を受けない。

## WebUI

- URL: `http://<hostname>:8080/`
- ライブラリ: aiohttp
- 認証: なし（同一ネットワーク内からのアクセスを想定）

### 表示項目

| 項目 | 説明 |
|---|---|
| 計測開始 | session_start の日時 |
| 直近スキャン | 最後のスキャンでの検出台数とその日時 |
| 直近の内訳 | near / medium / far の台数 |
| ピーク | session_start 以降で最も多かったスキャンの台数と日時 |
| 推移グラフ | 検出台数のSVG折れ線（1h / 3h / 12h、ホバーで詳細） |
| セッション一覧 | スキャン履歴のテーブル。下スクロールで過去を追加ロード |

### セッション一覧とメモ

- 初期表示は最新50件。下端までスクロールすると過去50件ずつ追加ロード
  （IntersectionObserverによるカーソルページング）
- auto-refresh時は新着行のみ取得して先頭に挿入
- 各行のメモ欄はクリックで編集、Enterまたはフォーカスアウトで自動保存

### API

| エンドポイント | メソッド | 説明 |
|---|---|---|
| `/` | GET | WebUI HTML |
| `/api/stats` | GET | 統計情報 (JSON) |
| `/api/history?hours=3` | GET | グラフ用の時系列データ |
| `/api/sessions?before_id=&limit=50` | GET | セッション一覧（過去方向、newest first） |
| `/api/sessions?after_id=&limit=50` | GET | セッション一覧（新着差分） |
| `/api/sessions/{id}/note` | PATCH | メモ保存（body: `{"note": "..."}`、500文字まで） |
| `/api/reset` | POST | session_start を現在時刻に更新 |

### セッションリセット

DBのデータは保持したまま `session_start` のみ更新する。
ピーク・直近表示はリセット後の計測に基づき再集計される。

## 設定値 (config.py / 環境変数)

| 設定名 | 環境変数 | デフォルト | 説明 |
|---|---|---|---|
| SCAN_DURATION | BLE_SCAN_DURATION | 30秒 | 1回のスキャン時間 |
| DB_PATH | BLE_DB_PATH | ~/ble_scanner.db | SQLiteファイルパス |
| SCAN_INTERVAL | BLE_SCAN_INTERVAL | 30秒 | 常駐モード（scan_loop）のみで使用 |
| LOST_THRESHOLD | BLE_LOST_THRESHOLD | 600秒 | レガシー（record_window）のみで使用 |

スキャンの実行間隔は `ble-survey.timer` の `OnUnitActiveSec`（デフォルト5分）で設定する。

## systemdサービス

```bash
sudo cp ble-scanner.service ble-survey.service ble-survey.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now ble-scanner.service   # WebUI
sudo systemctl enable --now ble-survey.timer      # 定期スキャン
```

- `ble-scanner.service`: WebUI常駐。異常終了時は10秒後に自動再起動
- `ble-survey.service`: oneshot。実行前に rfkill unblock + bluetoothd再起動（8秒待ち）
- `ble-survey.timer`: ブート1分後に初回、以後5分間隔。前回実行中は重複起動しない

サービスファイル内の `User=` / `WorkingDirectory=` は環境に合わせて変更すること。

## インストール手順

[README.md](README.md#インストール) を参照。
