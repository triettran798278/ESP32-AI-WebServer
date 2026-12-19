# Chapter 4 Measurement Summary (T01 DHT20 & T03 InnoLux BLE)

- **Mode:** `serial` | **Samples:** `120` | **Reconnect trials:** `5`

| STT | Chỉ số đo | Số lần đo | Trung bình | Min / Max | Mục tiêu |
|---:|---|---:|---:|---:|---:|
| 1 | Tỉ lệ đọc thành công DHT20 I2C (T01) | 120 | 100.0% | — | ≥ 99% |
| 2 | Nhiệt độ DHT20 (°C) | 120 | 33.47 | 33.4 / 33.5 | Ổn định môi trường |
| 3 | Độ ẩm DHT20 (%) | 120 | 58.76 | 58.5 / 59.3 | Ổn định môi trường |
| 4 | Tỉ lệ lỗi khung BLE InnoLab (T03) | 5287 khung | 0.00% | 0 lỗi / 5287 hợp lệ | < 5% |
| 5 | Độ rọi BLE InnoLab (lux) | 112 | 0.3 | 0.0 / 1.0 | Thay đổi theo sáng |
| 6 | Độ trễ truy vấn `Status 8` RTT (ms) | 120 | 100.3 | 14.9 / 1155.8 | < 1000 ms |
| 7 | Độ trễ truy vấn `InnoLux` RTT (ms) | 120 | 94.4 | 33.7 / 628.0 | < 1000 ms |
| 8 | Thời gian kết nối lại BLE (`InnoLuxEnable 0→1`) (s) | 5 | 10.21 | 9.80 / 10.98 | < 15 s |
| 9 | Thời gian có dữ liệu lux mới sau reconnect (s) | 5 | 10.21 | 9.80 / 10.98 | < 20 s |
| 10 | Số lần tự ngắt/kết nối lại BLE ngoài ý muốn | 120 | 1 lần | — | 0 lần |
