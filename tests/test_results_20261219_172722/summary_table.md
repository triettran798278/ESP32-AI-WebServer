# Chapter 4 Measurement Summary (T01 DHT20 & T03 InnoLux BLE)

- **Mode:** `http` | **Samples:** `120` | **Reconnect trials:** `0`

| STT | Chỉ số đo | Số lần đo | Trung bình | Min / Max | Mục tiêu |
|---:|---|---:|---:|---:|---:|
| 1 | Tỉ lệ đọc thành công DHT20 I2C (T01) | 120 | 100.0% | — | ≥ 99% |
| 2 | Nhiệt độ DHT20 (°C) | 120 | 33.29 | 33.2 / 33.5 | Ổn định môi trường |
| 3 | Độ ẩm DHT20 (%) | 120 | 59.15 | 59.0 / 59.3 | Ổn định môi trường |
| 4 | Tỉ lệ lỗi khung BLE InnoLab (T03) | 0 khung | — | 0 lỗi / 0 hợp lệ | < 5% |
| 5 | Độ rọi BLE InnoLab (lux) | 120 | 0.1 | 0.0 / 2.0 | Thay đổi theo sáng |
| 6 | Độ trễ truy vấn `Status 8` RTT (ms) | 120 | 874.7 | 100.9 / 5245.5 | < 1000 ms |
| 7 | Độ trễ truy vấn `InnoLux` RTT (ms) | 120 | 874.7 | 100.9 / 5245.5 | < 1000 ms |
| 8 | Thời gian kết nối lại BLE (`InnoLuxEnable 0→1`) (s) | 0 | — | — / — | < 15 s |
| 9 | Thời gian có dữ liệu lux mới sau reconnect (s) | 0 | — | — / — | < 20 s |
| 10 | Số lần tự ngắt/kết nối lại BLE ngoài ý muốn | 120 | 0 lần | — | 0 lần |
