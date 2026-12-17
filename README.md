# Xếp mảnh rập bằng sparrow + ghép khối (IT Hackathon 2026)

Ý tưởng (trong solve.py): dùng solver nesting **sparrow** để xếp k bộ hoàn chỉnh vào một dải cao 1500 mm
(bài toán nhỏ, hội tụ nhanh), thử k = 1..8, rồi lặp các khối tốt nhất dọc chiều dài 6000 mm
(quy hoạch động kiểu "knapsack không giới hạn" trên độ dài khối). Sau đó tự kiểm tra bằng Shapely;
nếu kiểm tra hỏng thì ghi nghiệm rỗng (an toàn).

## Thành phần
- solve.py          bộ giải. Cách dùng: python solve.py input.json output.json --budget 100 --threads 2 --sparrow PATH
- checker.py        checker độc lập theo đề: python checker.py input.json output.json
- batch.py          chạy trên mẫu ngẫu nhiên (seed 2026) hoặc theo chỉ số (--pick), rồi chấm bằng checker.py
- batch_original.py bản batch gốc của bạn (đường dẫn cứng), giữ lại để đối chiếu
- preview_results.csv kết quả chạy thử của mình (4 file)

## Cài đặt
1. Python 3.10+ và:  pip install shapely
2. Biên dịch sparrow (Rust >= 1.90). Lấy Rust: https://rustup.rs  (Windows/macOS/Linux)
       git clone https://github.com/JeroenGar/sparrow.git
       cd sparrow && cargo build --release
   Chương trình nằm ở  sparrow/target/release/sparrow  (Windows: sparrow.exe).
   Đã thử với sparrow 0.3.0 (commit 6186a79), Rust 1.91. Định dạng đầu vào của solve.py khớp bản 0.3.0;
   bản khác có thể đổi định dạng (orientation.rotation, min_item_separation).
3. Dữ liệu:  git clone https://github.com/miqua2308/ITHackathon.git ITH

## Chạy
    python solve.py ITH/train/set_000000.json out.json --budget 100 --threads 2 --sparrow sparrow/target/release/sparrow
    python checker.py ITH/train/set_000000.json out.json
    python batch.py 10 --data ITH/train --sparrow sparrow/target/release/sparrow --budget 100 --threads 2

--threads = số khối k chạy song song (mỗi khối dùng 1 worker). Máy nhiều lõi sẽ chạy tốt hơn máy mình.

## Giấy phép và luật
- sparrow dùng giấy phép MIT (c) 2025 Jeroen Gardeyn, KU Leuven: phải ghi nguồn trong proposal và báo cáo.
- Bài báo: Gardeyn, Vanden Berghe, Wauters, "An open-source heuristic to reboot 2D nesting research", arXiv:2509.13329.
- HÃY HỎI BAN TỔ CHỨC xem có được dùng chương trình ngoài (sparrow, viết bằng Rust) trong bài nộp không,
  và nộp code hay chỉ nộp kết quả. Đề không nói rõ điều này.
