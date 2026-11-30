# Scanner Bridge: máy đọc mã Hikrobot ID3000 → ô nhập liệu web

Dòng ID3000X/ID3000R **không có chế độ giả lập bàn phím (USB HID / keyboard wedge)**.
Bản USB của máy cũng chỉ hiện lên như một card mạng ảo (USB-to-Ethernet, mục 7.2 của tài liệu).
Kết quả đọc mã chỉ được gửi ra qua: SmartSDK, TCP Client, TCP Server, UDP, Serial RS-232,
FTP, Profinet, MELSEC/SLMP, EtherNet/IP, ModBus, Fins (mục 8.7).

App này nhận dữ liệu qua **TCP / UDP / RS-232**, rồi dùng Playwright điều khiển trình duyệt
để điền mã vào đúng ô bạn chọn và nhấn Enter. App gửi lệnh thẳng vào trình duyệt chứ không
giả lập bàn phím, nên vẫn chạy khi trình duyệt bị thu nhỏ, bị che, hoặc khi bạn đang làm việc
ở phần mềm khác.

## Cài đặt (Windows)

1. Cài Python 3.10 trở lên (khi cài, tích "Add Python to PATH").
2. Chạy `install.bat` (hoặc `pip install -r requirements.txt`).
3. Chạy `run.bat` (hoặc `python app.py`).

App mặc định dùng **Microsoft Edge** có sẵn trên Windows, hoặc chọn **Chrome**.
Nếu chọn "chromium" thì phải chạy thêm `python -m playwright install chromium`.

## Cài đặt trên máy đọc mã (phần mềm IDMVS)

1. Đặt Running Mode = **Normal** (mục 8.7: ở chế độ Test/Raw máy chỉ xuất qua SmartSDK).
2. Vào Communication Settings và chọn một giao thức:

| Trên máy đọc mã | Trong app chọn | Cần nhập |
|---|---|---|
| **TCP Client** (nên dùng): TCP Protocol = bật, TCP Dst Addr = IP của PC, TCP Dst Port = ví dụ 9000 | TCP Server trên PC | IP lắng nghe `0.0.0.0`, cổng 9000 |
| **TCP Server**: TCP Server Enable = bật, TCP Server Port | TCP Client trên PC | IP của máy đọc mã + cổng đó |
| **UDP**: UDP Dst Ip = IP của PC, UDP Dst Port | UDP | cổng đó |
| **Serial**: Baudrate/Data bits/Parity/Stop bits | Serial RS-232 | cổng COM với đúng các thông số đó |

3. Ở Data Processing (mục 8.8.2), nên bật *Output Barcode Enter Character* và/hoặc
   *Newline Character* để mỗi mã kết thúc bằng CR/LF. Trong app giữ "Kết thúc mã =
   Xuống dòng". Nếu không bật, chọn "Không có - tách theo thời gian nghỉ".
4. Nếu đã đặt *Output Start Text* / *Output Stop Text* trên máy thì nhập đúng các chuỗi
   đó vào ô "Bỏ tiền tố / Bỏ hậu tố" trong app để cắt đi.
5. PC và máy đọc mã phải cùng dải mạng. Windows Firewall có thể hỏi quyền mở cổng lần đầu:
   chọn **Allow**.

## Cách dùng

1. Nhập **Link web**, bấm **Mở trình duyệt**, rồi đăng nhập nếu trang cần. Khi tích
   "Giữ đăng nhập", phiên đăng nhập được lưu trong thư mục `browser_profile`.
2. Bấm **Chọn ô trên trang**, chuyển sang trình duyệt rồi bấm vào ô nhập liệu (Esc để huỷ).
   CSS selector của ô sẽ tự điền vào app. Bạn cũng có thể tự gõ selector,
   ví dụ `#barcode` hoặc `input[name="code"]`.
3. Bấm **Gửi vào ô** để thử.
4. Bấm **▶ Bắt đầu**. Từ giờ mỗi lần máy quét, mã sẽ được điền vào ô rồi nhấn Enter.
   Bạn có thể thu nhỏ trình duyệt và làm việc khác. **Đừng đóng** cửa sổ trình duyệt do app mở.

Cài đặt được lưu trong `config.json`. Tích "Tự chạy khi mở app" để app tự bắt đầu khi mở.

## Lưu ý

- Chỉ dùng cửa sổ trình duyệt do app mở. App không điều khiển được trình duyệt bạn mở bằng tay.
- Nếu ô nằm trong iframe, chế độ chọn ô không bắt được. Khi đó báo lại để mở rộng app.
- Nếu `fill` thông thường thất bại, app tự chuyển sang cách điền bằng JavaScript (log ghi "dùng JS").
- Nhật ký hiện từng mã đã nhập, mã bị bỏ qua (heartbeat, NoRead, trùng) và lỗi kết nối.
