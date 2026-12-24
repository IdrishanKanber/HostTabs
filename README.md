# HostTabs

HostTabs, ağ cihazlarına SSH, Telnet ve seri port üzerinden bağlanmanızı sağlar. Bağlantıları gruplara ayırabilir ve birden fazla oturumu sekmelerde yönetebilirsiniz.

## İndirme

[GitHub Releases](https://github.com/IdrishanKanber/HostTabs/releases) sayfasından işletim sisteminize uygun paketi indirin.

- **Windows x64** — `HostTabs-windows-x64.exe` imzasızdır. Dosyanın kaynağına güveniyorsanız SmartScreen uyarısında “Ek bilgi” → “Yine de çalıştır” seçeneklerini kullanın.
- **macOS 14 veya üzeri** — Apple Silicon (M serisi) için `HostTabs-macos-arm64.zip`, Intel işlemci için `HostTabs-macos-x64.zip` arşivini açın ve HostTabs’i Uygulamalar klasörüne taşıyın. İlk açılış engellenirse Sistem Ayarları → Gizlilik ve Güvenlik → “Yine de Aç” yolunu izleyin.
- **Linux x64** — `HostTabs-linux-x64.tar.gz` için glibc 2.35 veya üzeri gerekir (örneğin Ubuntu 22.04). İndirdiğiniz klasörde şu komutları çalıştırın.

```bash
tar -xzf HostTabs-linux-x64.tar.gz
./HostTabs
```

Uygulama menüsünde ve dock’ta kendi simgesiyle görünmesi için aynı klasörde şunları da çalıştırın, sonra oturumu kapatıp açın.

```bash
install -Dm755 HostTabs ~/.local/bin/HostTabs
install -Dm644 hosttabs.desktop ~/.local/share/applications/hosttabs.desktop
install -Dm644 hosttabs.png ~/.local/share/icons/hicolor/256x256/apps/hosttabs.png
```

Linux’ta seri port erişimi için `sudo usermod -aG dialout $USER` ile kullanıcıyı `dialout` grubuna ekleyin. Oturumu kapatıp yeniden açın.

## Hızlı bağlantı

Dosya oluşturmadan bağlanmak için ana penceredeki “Hızlı bağlantı” formuna adresi yazın. Sekme açıkken aynı form araç çubuğundaki “Hızlı bağlantı” düğmesiyle açılır. Hızlı bağlantının adresi, kullanıcı adı, parolası ve SSH sunucu anahtarı diske yazılmaz. Cihazı saklamak isterseniz sekmesine sağ tıklayıp “Dosyaya kaydet…” seçeneğini kullanın.

## Dosyalar ve parola

Bağlantılar, parolalar ve SSH sunucu anahtarları yalnızca şifreli `.hosttabs` dosyalarında saklanır. Her dosyanın kendi parolası vardır. **Unutulan parola kurtarılamaz.** Parolanızı güvenli bir yerde saklayın ve dosyanızı yedekleyin. Programın eski adı olan TermDeck ile oluşturulan `.termdeck` dosyaları da açılır. HostTabs dosya adlarını ve klasör yollarını düz metin olarak hatırlar.

## Geliştirme

Python 3.11 veya üzeriyle proje klasöründe sanal ortam oluşturun. Windows PowerShell’de etkinleştirme komutu olarak `.venv\Scripts\Activate.ps1` kullanın.

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
python -m hosttabs
pytest
pyinstaller hosttabs.spec
```

## Yeni sürüm

`pyproject.toml`, `src/hosttabs/__init__.py`, `tests/test_smoke.py` ve `tests/test_app.py` içindeki sürüm numarasını güncelleyin. Değişiklikleri commit edip GitHub’a gönderin. Ardından sürüme uygun etiketi oluşturup gönderin. Örneğin 0.1.1 için aşağıdaki komutları kullanın.

```bash
git tag v0.1.1
git push origin v0.1.1
```

Bütün paketlerin derleme ve testleri geçince GitHub Actions paketleri yayımlar. Yayımlamadan denemek için GitHub → Actions → Release → “Run workflow” yolunu izleyin.

Paketler LGPLv3 lisanslı Qt ve PySide6 içerir.
