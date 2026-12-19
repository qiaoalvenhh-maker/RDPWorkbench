using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
using System.Windows.Forms;

namespace RdpHost
{
    // 仅使用 IMsTscNonScriptable 的第一个方法 put_ClearTextPassword，用于把密码交给系统 RDP 控件。
    [ComImport, Guid("C1E6743A-41C1-4A74-832A-0DD06C1C7A0E"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    internal interface IMsTscNonScriptable
    {
        [PreserveSig]
        int put_ClearTextPassword([MarshalAs(UnmanagedType.BStr)] string rhs);
    }

    // 用于设置远程会话的文本/设备缩放因子（DesktopScaleFactor / DeviceScaleFactor）。
    [ComImport, Guid("302D8188-0052-4807-806A-362B628F9AC5"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    internal interface IMsRdpExtendedSettings
    {
        [PreserveSig]
        int put_Property(
            [MarshalAs(UnmanagedType.BStr)] string bstrPropertyName,
            [In, MarshalAs(UnmanagedType.Struct)] ref object pValue);
        [PreserveSig]
        int get_Property(
            [MarshalAs(UnmanagedType.BStr)] string bstrPropertyName,
            [Out, MarshalAs(UnmanagedType.Struct)] out object pValue);
    }

    // 直接使用 Windows 自带的 mstscax.dll ActiveX 控件（MsTscAxNotSafeForScripting）。
    public class RdpAxHost : AxHost
    {
        public RdpAxHost() : base("8b918b82-7985-4c24-89df-c33ad2bbfbcd") { }
        public object Ocx { get { return GetOcx(); } }
    }

    static class NativeMethods
    {
        [DllImport("user32.dll")]
        public static extern bool SetProcessDpiAwarenessContext(IntPtr value);
        [DllImport("user32.dll")]
        public static extern bool SetProcessDPIAware();
    }

    static class Program
    {
        static StreamWriter output;

        static void Emit(string line)
        {
            try
            {
                output.WriteLine(line);
                output.Flush();
            }
            catch { }
        }

        static string Arg(string[] args, string name, string fallback)
        {
            for (int i = 0; i < args.Length - 1; i++)
            {
                if (string.Equals(args[i], name, StringComparison.OrdinalIgnoreCase))
                    return args[i + 1];
            }
            return fallback;
        }

        static object Get(object target, string prop)
        {
            return target.GetType().InvokeMember(prop, BindingFlags.GetProperty, null, target, null);
        }

        static void Set(object target, string prop, object value)
        {
            target.GetType().InvokeMember(prop, BindingFlags.SetProperty, null, target, new object[] { value });
        }

        static object Call(object target, string method)
        {
            return target.GetType().InvokeMember(method, BindingFlags.InvokeMethod, null, target, null);
        }

        static object Call(object target, string method, params object[] args)
        {
            return target.GetType().InvokeMember(method, BindingFlags.InvokeMethod, null, target, args);
        }

        static void TrySet(object target, string prop, object value)
        {
            if (target == null) return;
            try { Set(target, prop, value); } catch { }
        }

        static void SetExtended(object ocx, string name, uint value)
        {
            try
            {
                var ext = ocx as IMsRdpExtendedSettings;
                if (ext == null) return;
                object v = value;
                ext.put_Property(name, ref v);
            }
            catch { }
        }

        static string OneLine(string text)
        {
            return (text ?? "").Replace('\r', ' ').Replace('\n', ' ');
        }

        [STAThread]
        static void Main(string[] args)
        {
            output = new StreamWriter(Console.OpenStandardOutput(), new UTF8Encoding(false));
            output.AutoFlush = true;

            try { NativeMethods.SetProcessDpiAwarenessContext(new IntPtr(-4)); }
            catch
            {
                try { NativeMethods.SetProcessDPIAware(); } catch { }
            }

            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);

            string title = Arg(args, "--title", "RDP");
            string server = Arg(args, "--server", "");
            string username = Arg(args, "--username", "");
            string domain = Arg(args, "--domain", "");
            bool clipboard = Arg(args, "--clipboard", "1") != "0";
            int port = 3389, desktopW = 1280, desktopH = 800;
            int desktopScale = 100, deviceScale = 100;
            int.TryParse(Arg(args, "--port", "3389"), out port);
            int.TryParse(Arg(args, "--desktop-width", "1280"), out desktopW);
            int.TryParse(Arg(args, "--desktop-height", "800"), out desktopH);
            int.TryParse(Arg(args, "--desktop-scale", "100"), out desktopScale);
            int.TryParse(Arg(args, "--device-scale", "100"), out deviceScale);
            if (port <= 0 || port > 65535) port = 3389;
            if (desktopW < 640) desktopW = 640;
            if (desktopH < 480) desktopH = 480;
            if (desktopScale < 100) desktopScale = 100;
            if (deviceScale < 100) deviceScale = 100;

            var form = new Form
            {
                Text = title,
                FormBorderStyle = FormBorderStyle.None,
                ShowInTaskbar = false,
                StartPosition = FormStartPosition.Manual,
                Location = new Point(-32000, -32000),
                Size = new Size(960, 600),
                BackColor = Color.Black,
                KeyPreview = false
            };
            var ax = new RdpAxHost { Dock = DockStyle.Fill, BackColor = Color.Black };
            form.Controls.Add(ax);

            object ocx = null;
            bool connectCalled = false;
            bool everConnected = false;
            bool resizing = false;
            DateTime resizeStarted = DateTime.MinValue;
            DateTime connectStarted = DateTime.MinValue;
            int lastReported = 0;

            // IMsTscAx::Connected 的返回值：0=已断开，1=已连接，2=正在连接。
            var stateTimer = new System.Windows.Forms.Timer { Interval = 250 };
            stateTimer.Tick += delegate
            {
                if (!connectCalled || ocx == null) return;
                int connected = 0;
                try { connected = Convert.ToInt32(Get(ocx, "Connected")); } catch { }
                double elapsed = (DateTime.UtcNow - connectStarted).TotalSeconds;
                if (connected == 1)
                {
                    everConnected = true;
                    resizing = false;
                    if (lastReported != 1)
                    {
                        lastReported = 1;
                        Emit("STATE 1");
                    }
                }
                else if (everConnected)
                {
                    if (resizing && (DateTime.UtcNow - resizeStarted).TotalSeconds < 12.0)
                        return;
                    resizing = false;
                    if (lastReported != 0)
                    {
                        lastReported = 0;
                        Emit("STATE 0");
                        stateTimer.Stop();
                    }
                }
                else if (connected == 2 && elapsed <= 30.0)
                {
                    if (lastReported != 2)
                    {
                        lastReported = 2;
                        Emit("STATE 2");
                    }
                }
                else if (elapsed > 3.0)
                {
                    // 尚未连接成功就回到断开状态，或 30 秒仍未建立连接，视为连接失败。
                    lastReported = 0;
                    Emit("STATE 0");
                    stateTimer.Stop();
                }
            };

            form.Shown += delegate
            {
                Emit("HWND " + form.Handle.ToInt64());
                try
                {
                    ocx = ax.Ocx;
                    if (ocx == null)
                    {
                        Emit("ERROR 无法创建系统远程桌面控件，请确认系统已安装远程桌面组件 mstscax.dll");
                        Emit("STATE 0");
                        return;
                    }
                    Set(ocx, "Server", server);
                    Set(ocx, "UserName", username);
                    Set(ocx, "Domain", domain);
                    SetExtended(ocx, "DesktopScaleFactor", (uint)desktopScale);
                    SetExtended(ocx, "DeviceScaleFactor", (uint)deviceScale);
                    TrySet(ocx, "ColorDepth", 32);
                    TrySet(ocx, "DesktopWidth", desktopW);
                    TrySet(ocx, "DesktopHeight", desktopH);
                    object adv = null;
                    try { adv = Get(ocx, "AdvancedSettings"); } catch { }
                    if (adv != null)
                    {
                        TrySet(adv, "RDPPort", port);
                        TrySet(adv, "EnableCredSspSupport", true);
                        TrySet(adv, "SmartSizing", false);
                        TrySet(adv, "DisplayConnectionBar", false);
                        TrySet(adv, "PinConnectionBar", false);
                        TrySet(adv, "GrabFocusOnConnect", true);
                        TrySet(adv, "EnableWindowsKey", 1);
                        TrySet(adv, "RedirectClipboard", clipboard ? 1 : 0);
                    }
                    object adv2 = null;
                    try { adv2 = Get(ocx, "AdvancedSettings2"); } catch { }
                    if (adv2 != null)
                    {
                        TrySet(adv2, "EnableCredSspSupport", true);
                        TrySet(adv2, "SmartSizing", false);
                        TrySet(adv2, "DisplayConnectionBar", false);
                        TrySet(adv2, "GrabFocusOnConnect", true);
                        TrySet(adv2, "RedirectClipboard", clipboard ? 1 : 0);
                    }
                }
                catch (Exception ex)
                {
                    Emit("ERROR " + OneLine(ex.Message));
                }
            };

            var reader = new Thread(delegate()
            {
                try
                {
                    var input = new StreamReader(Console.OpenStandardInput(), Encoding.UTF8);
                    string line;
                    while ((line = input.ReadLine()) != null)
                    {
                        if (line == "GO" || line.StartsWith("GO "))
                        {
                            string b64 = line.Length > 3 ? line.Substring(3).Trim() : "";
                            string password = "";
                            try
                            {
                                if (b64.Length > 0)
                                    password = Encoding.UTF8.GetString(Convert.FromBase64String(b64));
                            }
                            catch { }
                            try
                            {
                                form.BeginInvoke((Action)delegate
                                {
                                    if (ocx == null) return;
                                    if (password.Length > 0)
                                    {
                                        try
                                        {
                                            var ns = ocx as IMsTscNonScriptable;
                                            if (ns != null)
                                            {
                                                int hr = ns.put_ClearTextPassword(password);
                                                if (hr != 0) Emit("ERROR 设置密码失败 0x" + hr.ToString("X8"));
                                            }
                                        }
                                        catch (Exception ex)
                                        {
                                            Emit("ERROR 设置密码失败 " + OneLine(ex.Message));
                                        }
                                    }
                                    try
                                    {
                                        connectCalled = true;
                                        connectStarted = DateTime.UtcNow;
                                        lastReported = 0;
                                        Call(ocx, "Connect");
                                        stateTimer.Start();
                                        ax.Focus();
                                    }
                                    catch (Exception ex)
                                    {
                                        Emit("ERROR " + OneLine(ex.Message));
                                        Emit("STATE 0");
                                    }
                                });
                            }
                            catch { }
                        }
                        else if (line.StartsWith("RESIZE "))
                        {
                            string[] parts = line.Split(' ');
                            int newW, newH;
                            if (parts.Length >= 3
                                && int.TryParse(parts[1], out newW)
                                && int.TryParse(parts[2], out newH)
                                && newW >= 640 && newH >= 480)
                            {
                                try
                                {
                                    form.BeginInvoke((Action)delegate
                                    {
                                        if (ocx == null) return;
                                        resizing = true;
                                        resizeStarted = DateTime.UtcNow;
                                        try
                                        {
                                            form.Size = new Size(newW, newH);
                                            ax.Size = new Size(newW, newH);
                                        }
                                        catch { }
                                        bool updated = false;
                                        try
                                        {
                                            Call(ocx, "UpdateSessionDisplaySettings",
                                                (uint)newW, (uint)newH, (uint)newW, (uint)newH,
                                                (uint)0, (uint)desktopScale, (uint)deviceScale);
                                            updated = true;
                                        }
                                        catch { }
                                        if (!updated)
                                        {
                                            try
                                            {
                                                Set(ocx, "DesktopWidth", newW);
                                                Set(ocx, "DesktopHeight", newH);
                                                Call(ocx, "Reconnect");
                                            }
                                            catch
                                            {
                                                resizing = false;
                                            }
                                        }
                                    });
                                }
                                catch { }
                            }
                        }
                        else if (line == "FOCUS")
                        {
                            try
                            {
                                form.BeginInvoke((Action)delegate
                                {
                                    try { ax.Focus(); } catch { }
                                });
                            }
                            catch { }
                        }
                        else if (line == "DISCONNECT")
                        {
                            try
                            {
                                form.BeginInvoke((Action)delegate
                                {
                                    try { if (ocx != null) Call(ocx, "Disconnect"); } catch { }
                                });
                            }
                            catch { }
                        }
                    }
                }
                catch { }

                // 主程序关闭了标准输入（退出或崩溃），宿主窗口随之退出，避免残留进程。
                try
                {
                    form.BeginInvoke((Action)delegate { form.Close(); });
                }
                catch { }
            });
            reader.IsBackground = true;
            reader.Start();

            form.FormClosing += delegate
            {
                stateTimer.Stop();
                try { if (ocx != null) Call(ocx, "Disconnect"); } catch { }
            };

            Application.Run(form);
        }
    }
}
