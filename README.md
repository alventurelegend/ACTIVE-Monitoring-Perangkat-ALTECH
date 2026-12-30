# ACTIVE-Monitoring-Perangkat-ALTECH

Dashboard lokal untuk memantau perangkat jaringan melalui ping ICMP. Status, latensi, jitter, dan packet loss diperbarui otomatis.

## Struktur folder

```text
monitoring/
|-- data/                  # Daftar perangkat dan pengaturan monitoring
|-- frontend/
|   |-- assets/            # Logo
|   |-- css/               # Stylesheet
|   |-- js/                # JavaScript frontend
|   |-- index.html
|   `-- login.html
|-- tests/                 # Unit test
|-- server.py              # Backend dan entry point
`-- README.md
```

## Cara menjalankan di Windows

1. Pastikan Python 3 terpasang.
2. Buka folder project `E:\DOWNLOAD\monitoring` di VS Code.
3. Buka terminal VS Code melalui **Terminal → New Terminal**.
4. Jalankan perintah berikut:

   ```powershell
   python --version
   python server.py
   ```

   Jika perintah `python` tidak dikenali, coba `py -3 server.py`.
5. Biarkan terminal tetap berjalan, lalu buka [http://127.0.0.1:8765](http://127.0.0.1:8765) di browser.
6. Login dengan username `alga` dan password `alga5y6y7`, kemudian tambahkan nama dan IP perangkat.
7. Untuk menghentikan server, kembali ke terminal lalu tekan **Ctrl+C**.

Project menggunakan Python standard library; tidak perlu memasang dependency tambahan. Daftar perangkat disimpan di `data\devices.json`. Server hanya menerima koneksi dari komputer lokal.

Kredensial default dapat diganti melalui environment variable `MONITOR_USERNAME` dan `MONITOR_PASSWORD`. Sesi login disimpan di cookie HttpOnly dan kedaluwarsa setelah 12 jam. Jangan mengekspos server ini ke internet atau jaringan publik.

Logo ALTECH pada halaman login dan dashboard serta ikon tab situs menggunakan aset lokal `frontend\assets\altech.png`.

## Menjalankan dengan PM2

Gunakan [ecosystem.config.js](./ecosystem.config.js) agar PM2 hanya memantau `server.py` dan mengabaikan folder `data`. Folder tersebut berubah setiap kali perangkat ditambah atau dihapus; jika perubahan data memicu restart PM2, sesi login yang tersimpan di memori akan hilang.

Setelah menyalin konfigurasi ini ke VPS, ganti proses lama lalu mulai ulang dengan konfigurasi baru:

```sh
pm2 delete monitori
pm2 start ecosystem.config.js
pm2 save
```

## Metrik

- Interval ping bisa diatur dari dashboard antara 1–60 detik dan tersimpan di `data\settings.json`.
- Secara default ping dilakukan setiap 1 detik untuk setiap perangkat.
- Perangkat berstatus online jika ping berhasil.
- Jitter adalah selisih absolut latensi dari dua ping sukses yang berurutan.
- Packet loss dihitung dari maksimal 20 ping terakhir.
- Grafik kartu menampilkan maksimal 20 sampel terbaru; backend menyimpan 60 sampel.
- Terminal tunggal menampilkan perintah dan hasil ping terbaru dari seluruh perangkat dalam satu stream.
- Notifikasi layar muncul saat perangkat offline atau latensi mencapai 100 ms; pemberitahuan pemulihan muncul saat kondisi normal kembali.
- Dashboard menyediakan tombol mode terang/gelap di bagian atas; pilihan tema tersimpan di browser.
- Dashboard menyediakan tombol layar penuh; keluar melalui tombol yang sama atau tombol Esc.

Pastikan firewall perangkat mengizinkan ICMP echo request. Beberapa jaringan atau perangkat memblokir ping; perangkat tersebut akan terlihat offline meskipun layanan lain pada perangkat masih dapat diakses.
