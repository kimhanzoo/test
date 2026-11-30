# Scanner Bridge: máy đọc mã Hikrobot ID3000 → ô nhập liệu web

Dòng ID3000X/ID3000R **không có chế độ giả lập bàn phím (USB HID / keyboard wedge)**.
Bản USB của máy cũng chỉ hiện lên như một card mạng ảo (USB-to-Ethernet, mục 7.2 của tài liệu).
Kết quả đọc mã chỉ được gửi ra qua: SmartSDK, TCP Client, TCP Server, UDP, Serial RS-232,
FTP, Profinet, MELSEC/SLMP, EtherNet/IP, ModBus, Fins (mục 8.7).

App này nhận dữ liệu qua **TCP / UDP / RS-232**, rồi điền mã vào đúng ô bạn chọn trên trang web
và nhấn Enter. Trang web hiển thị **ngay trong cửa sổ app** (trình duyệt Chromium nhúng sẵn, không
cần Edge/Chrome riêng). App gửi dữ liệu thẳng vào trang chứ không giả lập bàn phím, nên vẫn chạy
khi app bị thu nhỏ hoặc bạn đang làm việc ở phần mềm khác.

## Cài đặt (Windows)

1. Cài Python 3.10 trở lên (khi cài, tích "Add Python to PATH").
2. Chạy `install.bat` (hoặc `pip install -r requirements.txt`).
3. Chạy `run.bat` (hoặc `python app.py`).

Bước 2 tải thư viện PySide6 (khoảng 200–300 MB), nên lần đầu sẽ mất vài phút.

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

Cửa sổ app có 3 phần: **cột cài đặt bên trái**, **trang web bên phải**, **nhật ký bên dưới**.

1. **Bước 1, kết nối:** chọn kiểu kết nối và cổng. Khung màu xanh nhạt ghi sẵn những gì cần
   đặt trên IDMVS, kèm các IP của PC. Hãy chọn IP **cùng dải** với máy đọc mã. Để "IP lắng nghe" là
   `0.0.0.0` để nghe trên mọi card mạng.
2. **Bước 2, chọn ô:**
   - Gõ link web vào thanh địa chỉ của khung web rồi nhấn Enter. Đăng nhập nếu trang cần.
     Phiên đăng nhập được lưu trong thư mục `web_data`.
   - Bấm **🎯 Chọn ô trên trang** rồi bấm vào ô cần điền mã (Esc để huỷ).
   - Bấm **★ Đặt làm trang nhập liệu** để lần sau app tự mở trang này.
   - Bấm **Gửi thử** để kiểm tra.
3. **Bước 3, xử lý dữ liệu** (không bắt buộc): bỏ tiền tố/hậu tố, bỏ qua chuỗi như `NoRead`, bỏ mã trùng.
4. Bấm **▶ Bắt đầu** ở góc trên bên phải. Thanh trên cùng cho biết:
   - đang chạy hay đã dừng,
   - IP của máy đọc mã đang kết nối (chấm xanh), hoặc "Đang chờ thiết bị" (chấm vàng),
   - số mã đã nhập và số lỗi.

Sau đó bạn có thể thu nhỏ app và làm việc khác. Mã vẫn được điền và nhấn Enter.
Mỗi lần nhập, ô trên trang sẽ nháy viền xanh. Cài đặt được **lưu tự động** vào `config.json`.

"Sau khi nhập" có 3 lựa chọn:
- **Phím Enter thật** (mặc định): giống hệt người gõ phím. Web nào cũng nhận.
- **Enter bằng JavaScript**: dự phòng cho trường hợp hiếm.
- **Không nhấn Enter.**

## Lưu ý

- Ô nhập nằm trong iframe thì chế độ chọn ô không bắt được. Khi đó báo lại để mở rộng app.
- Một số trang như đăng nhập Google có thể chặn trình duyệt nhúng. Các trang web nội bộ hoặc
  thương mại thông thường không bị ảnh hưởng.
- Nếu trang đang tải lại sau khi nhấn Enter, app sẽ chờ tối đa 8 giây cho ô nhập xuất hiện lại
  rồi mới nhập mã tiếp theo.
- Nhật ký hiện từng mã đã nhập, mã bị bỏ qua (heartbeat, NoRead, trùng) và lỗi kết nối.
