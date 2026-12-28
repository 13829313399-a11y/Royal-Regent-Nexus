// Portable .NET Framework helper for the interactive Windows session.
// There is no account token, file read API, URL downloader or command execution endpoint.
using System;
using System.Collections.Generic;
using System.Collections.Specialized;
using System.Drawing;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Reflection;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Windows.Forms;

internal sealed class ShippingCopy
{
    const int MaxBytes = 64 * 1024 * 1024;
    const string Title = "船务复制助手";
    static readonly Encoding UTF8 = new UTF8Encoding(false, true);
    readonly string host, key, site;
    readonly string bridge;
    long requestCounter, lastPublished;
    readonly TcpListener server;
    readonly Control ui = new Control();
    readonly SemaphoreSlim slots = new SemaphoreSlim(6);

    static void Require(bool valid)
    {
        if (!valid) throw new InvalidDataException();
    }

    ShippingCopy(string[] config)
    {
        Require(config.Length == 4);
        var origin = new Uri(config[0], UriKind.Absolute);
        site = origin.GetLeftPart(UriPartial.Authority);
        Require((origin.Scheme == "http" || origin.Scheme == "https") &&
            site == config[0] && origin.UserInfo.Length == 0 &&
            Regex.IsMatch(site, @"\Ahttps?://[A-Za-z0-9.:\[\]-]+\z"));
        int port = int.Parse(config[1]);
        Require(port >= 20000 && port < 40000);
        host = "127.0.0.1:" + port;
        key = config[3];
        Require(Regex.IsMatch(config[2], @"\A[a-f0-9]{32}\z") && Regex.IsMatch(key, @"\A[a-f0-9]{32}\z"));
        using (var reader = new StreamReader(Assembly.GetExecutingAssembly().GetManifestResourceStream("Bridge.html")))
            bridge = reader.ReadToEnd().Replace("PROOF_TOKEN", config[2]).Replace("SITE_ORIGIN", site);
        server = new TcpListener(IPAddress.Loopback, port);
        server.ExclusiveAddressUse = true;
    }

    [STAThread]
    public static void Main()
    {
        Application.EnableVisualStyles();
        try {
            string path = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "copy.cfg");
            new ShippingCopy(File.ReadAllLines(path, UTF8)).Run();
        } catch (SocketException) {
            MessageBox.Show("助手已启动或本机端口被占用。请查看任务栏托盘。", Title);
        } catch (Exception) {
            MessageBox.Show("无法启动。请从船务页面重新下载并完整解压，保留同目录下的 copy.cfg。", Title);
        }
    }

    void Run()
    {
        ui.CreateControl();
        server.Start(8);
        using (var menu = new ContextMenuStrip())
        using (var icon = new NotifyIcon { Text = Title, Icon = SystemIcons.Application, ContextMenuStrip = menu }) {
            menu.Items.Add("已配对 " + site).Enabled = false;
            menu.Items.Add("退出助手", null, delegate { Application.ExitThread(); });
            icon.Visible = true;
            icon.ShowBalloonTip(4000, Title, "已启动，请回到 " + site + " 点击「复制」。", ToolTipIcon.Info);
            var thread = new Thread(Accept) { IsBackground = true };
            thread.Start();
            Application.Run();
            icon.Visible = false;
        }
        server.Stop();
        ui.Dispose();
    }

    void Accept()
    {
        for (;;) {
            TcpClient client;
            try { client = server.AcceptTcpClient(); }
            catch (SocketException) { return; }
            catch (ObjectDisposedException) { return; }
            if (!slots.Wait(0)) { client.Close(); continue; }
            ThreadPool.QueueUserWorkItem(delegate(object value) {
                try { using (var connection = (TcpClient)value) Handle(connection); }
                catch (Exception) { /* A disconnected browser must not terminate the tray application. */ }
                finally { slots.Release(); }
            }, client);
        }
    }

    static void Reply(Stream output, string status, byte[] bytes, string type)
    {
        string headers = "HTTP/1.1 " + status + "\r\nConnection: close\r\nCache-Control: no-store\r\n" +
            "X-Frame-Options: DENY\r\nX-Content-Type-Options: nosniff\r\nReferrer-Policy: same-origin\r\n" +
            "Content-Security-Policy: default-src 'none'; connect-src 'self'; frame-ancestors 'none'; " +
            "base-uri 'none'; form-action 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'\r\n" +
            "Content-Type: " + type + "; charset=utf-8\r\nContent-Length: " + bytes.Length + "\r\n\r\n";
        byte[] prefix = Encoding.ASCII.GetBytes(headers);
        output.Write(prefix, 0, prefix.Length);
        output.Write(bytes, 0, bytes.Length);
    }

    // One bounded HTTP/1.1 request per connection. No CORS, proxies or arbitrary paths.
    void Handle(TcpClient connection)
    {
        connection.ReceiveTimeout = 8000;
        connection.SendTimeout = 8000;
        var output = connection.GetStream();
        // Only buffer reads. Rejected requests can have unread body bytes in the buffer.
        using (var stream = new BufferedStream(output, 32768)) {
            try {
                var head = new StringBuilder();
                var deadline = DateTime.UtcNow.AddSeconds(10);
                for (;;) {
                    Require(head.Length < 16384 && DateTime.UtcNow < deadline);
                    int b = stream.ReadByte();
                    if (b < 0) return;
                    head.Append((char)b);
                    int n = head.Length;
                    if (b == 10 && n >= 4 && head[n-2] == '\r' && head[n-3] == '\n' && head[n-4] == '\r') break;
                }
                string[] lines = head.ToString().Split(new[] { "\r\n" }, StringSplitOptions.RemoveEmptyEntries);
                var headers = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
                for (int i = 1; i < lines.Length; i++) {
                    int k = lines[i].IndexOf(':');
                    Require(k > 0);
                    headers.Add(lines[i].Substring(0, k), lines[i].Substring(k+1).Trim());
                }
                Require(headers["Host"] == host && !headers.ContainsKey("Transfer-Encoding"));
                if (lines[0] == "GET /shipping-copy HTTP/1.1") {
                    long requestId = Interlocked.Increment(ref requestCounter);
                    Reply(output, "200 OK", UTF8.GetBytes(bridge.Replace("REQUEST_ID", requestId.ToString())), "text/html");
                    return;
                }
                Require(lines[0] == "POST /copy HTTP/1.1" && headers["Origin"] == "http://" + host &&
                        headers["Content-Type"] == "application/octet-stream" && headers["X-RR-Key"] == key);
                long request = long.Parse(headers["X-RR-Request"]);
                Require(request > 0 && request <= Interlocked.Read(ref requestCounter));
                int length = int.Parse(headers["Content-Length"]);
                Require(length > 0 && length <= MaxBytes);
                byte[] bytes = new byte[length];
                for (int offset = 0; offset < length;) {
                    int read = stream.Read(bytes, offset, length - offset);
                    Require(read > 0 && DateTime.UtcNow < deadline);
                    offset += read;
                }
                int copied = Publish(bytes, request);
                Reply(output, "200 OK", UTF8.GetBytes(copied.ToString()), "text/plain");
            } catch (Exception) {
                Reply(output, "400 Bad Request", new byte[0], "text/plain");
            }
        }
    }

    static bool IsDirectory(string path)
    {
        return (File.GetAttributes(path) & (FileAttributes.Directory | FileAttributes.ReparsePoint)) == FileAttributes.Directory;
    }

    static void RemoveBatch(string path)
    {
        try {
            if (!IsDirectory(path)) return;
            foreach (string file in Directory.EnumerateFiles(path)) {
                if (Regex.IsMatch(file, @"\.xlsx?\z", RegexOptions.IgnoreCase) &&
                    (File.GetAttributes(file) & FileAttributes.ReparsePoint) == 0) File.Delete(file);
            }
            Directory.Delete(path, false);
        } catch (IOException) { }
        catch (UnauthorizedAccessException) { }
    }

    static string SafeName(string input)
    {
        string name = Regex.Replace(input, @"[\x00-\x1F<>:""/\\|?*\u202A-\u202E\u2066-\u2069]", "_").Trim(' ', '.');
        Require(Regex.IsMatch(name, @"^.+\.xlsx?\z", RegexOptions.IgnoreCase));
        if (Regex.IsMatch(name, @"^(con|prn|aux|nul|com\d|lpt\d) *\.", RegexOptions.IgnoreCase)) name = "_" + name;
        return name;
    }

    static bool Workbook(byte[] bytes, int start, int count, string filename)
    {
        if (count < 8) return false;
        byte[] signature = filename.EndsWith(".xlsx", StringComparison.OrdinalIgnoreCase)
            ? new byte[] { 0x50, 0x4b, 3, 4 } : new byte[] { 0xd0, 0xcf, 0x11, 0xe0, 0xa1, 0xb1, 0x1a, 0xe1 };
        for (int i = 0; i < signature.Length; i++) if (bytes[start + i] != signature[i]) return false;
        return true;
    }

    int Publish(byte[] bytes, long request)
    {
        string root = Path.Combine(Path.GetTempPath(), "RR-Shipping-Copy");
        Directory.CreateDirectory(root);
        Require(IsDirectory(root));
        foreach (string old in Directory.EnumerateDirectories(root, "batch-*")) {
            if (Regex.IsMatch(Path.GetFileName(old), @"\Abatch-[a-f0-9]{32}\z") &&
                Directory.GetLastWriteTimeUtc(old) < DateTime.UtcNow.AddDays(-1)) RemoveBatch(old);
        }
        string folder = Path.Combine(root, "batch-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(folder);
        Require(IsDirectory(folder));
        var paths = new StringCollection();
        try {
            using (var reader = new BinaryReader(new MemoryStream(bytes))) {
                int count = reader.ReadInt32();
                Require(count >= 1 && count <= 100);
                for (int i = 0; i < count; i++) {
                    int size = reader.ReadInt32();
                    Require(size > 0 && size <= 1024);
                    string name = SafeName(UTF8.GetString(reader.ReadBytes(size)));
                    int length = reader.ReadInt32();
                    int offset = (int)reader.BaseStream.Position;
                    Require(length > 0 && length <= bytes.Length - offset && Workbook(bytes, offset, length, name));
                    string path = Path.Combine(folder, name);
                    int version = 1;
                    while (File.Exists(path)) {
                        path = Path.Combine(folder, Path.GetFileNameWithoutExtension(name) +
                            " (" + (++version) + ")" + Path.GetExtension(name));
                    }
                    using (var file = new FileStream(path, FileMode.CreateNew, FileAccess.Write, FileShare.None))
                        file.Write(bytes, offset, length);
                    reader.BaseStream.Position += length;
                    paths.Add(path);
                }
                Require(reader.BaseStream.Position == bytes.Length);
            }
            ui.Invoke(new Action(delegate {
                // An older, slower tab must not overwrite a newer copy.
                Require(request > lastPublished);
                Clipboard.SetFileDropList(paths);
                lastPublished = request;
                var actual = Clipboard.GetFileDropList();
                Require(actual.Count == paths.Count);
                foreach (string path in paths) Require(actual.Contains(path));
            }));
            return paths.Count;
        } catch {
            RemoveBatch(folder);
            throw;
        }
    }
}
