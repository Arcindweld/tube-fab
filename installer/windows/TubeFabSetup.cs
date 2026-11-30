// TubeFab Setup - one-file Windows installer.
// Compiled by build_setup.ps1 with the C# compiler that ships with Windows (.NET Framework 4.x),
// with the Windows bundle zip embedded as a resource.  It asks once, unpacks to a temporary folder,
// runs install.ps1 (the same script as the zip install: per-user, no admin) and offers to start
// TubeFab.  C# 5 only (the built-in compiler).
using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Threading;
using System.Windows.Forms;

static class TubeFabSetup
{
    const string Title = "TubeFab Setup";

    static string Version()
    {
        var v = Assembly.GetExecutingAssembly().GetName().Version;
        return v.Major + "." + v.Minor + "." + v.Build;
    }

    [STAThread]
    static int Main(string[] args)
    {
        bool quiet = Array.IndexOf(args, "/quiet") >= 0 || Array.IndexOf(args, "/S") >= 0;
        Application.EnableVisualStyles();
        string ver = Version();
        if (!quiet)
        {
            var ok = MessageBox.Show(
                "Install TubeFab " + ver + " for this Windows user?\n\n" +
                "  -  TubeFab add-in for Autodesk Fusion\n" +
                "  -  TubeFab standalone app (Start menu and desktop)\n\n" +
                "No admin rights needed. Open source (MIT License).",
                Title, MessageBoxButtons.OKCancel, MessageBoxIcon.Information);
            if (ok != DialogResult.OK) return 1;
        }

        string tmp = Path.Combine(Path.GetTempPath(), "TubeFabSetup_" + Guid.NewGuid().ToString("N"));
        string output = "";
        int code = -1;
        Exception error = null;

        var form = new Form();
        form.Text = Title;
        form.ClientSize = new Size(420, 96);
        form.FormBorderStyle = FormBorderStyle.FixedDialog;
        form.StartPosition = FormStartPosition.CenterScreen;
        form.MaximizeBox = false;
        form.MinimizeBox = false;
        form.ControlBox = false;
        form.ShowInTaskbar = true;
        try { form.Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath); } catch { }
        var label = new Label();
        label.Text = "Installing TubeFab " + ver + "...";
        label.SetBounds(16, 16, 388, 22);
        var bar = new ProgressBar();
        bar.Style = ProgressBarStyle.Marquee;
        bar.MarqueeAnimationSpeed = 30;
        bar.SetBounds(16, 48, 388, 22);
        form.Controls.Add(label);
        form.Controls.Add(bar);

        form.Shown += delegate
        {
            var t = new Thread(delegate ()
            {
                try { code = Install(tmp, out output); }
                catch (Exception e) { error = e; }
                finally { form.BeginInvoke(new MethodInvoker(form.Close)); }
            });
            t.IsBackground = true;
            t.Start();
        };
        if (quiet) { form.WindowState = FormWindowState.Minimized; }
        Application.Run(form);
        try { Directory.Delete(tmp, true); } catch { }

        if (error != null || code != 0)
        {
            string why = error != null ? error.Message : output.Trim();
            if (why.Length > 1500) why = why.Substring(why.Length - 1500);
            if (!quiet)
                MessageBox.Show("TubeFab could not be installed.\n\n" + why, Title,
                                MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 2;
        }
        if (quiet) return 0;

        string note = "TubeFab " + ver + " is installed.\n\n" +
                      "Fusion add-in: start Fusion and look for the TUBEFAB panel on the Design > Solid tab.";
        if (Process.GetProcessesByName("Fusion360").Length > 0)
            note += " Fusion is open now: restart it to load the add-in.";
        note += "\n\nStandalone app: Start menu > TubeFab, or the TubeFab icon on your desktop.\n\nStart TubeFab now?";
        if (MessageBox.Show(note, Title, MessageBoxButtons.YesNo, MessageBoxIcon.Information) == DialogResult.Yes)
        {
            string app = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                                      "Programs", "TubeFab");
            var psi = new ProcessStartInfo(Path.Combine(app, "python", "pythonw.exe"),
                                           "\"" + Path.Combine(app, "tubefab_app.py") + "\"");
            psi.WorkingDirectory = app;
            psi.UseShellExecute = false;
            try { Process.Start(psi); } catch (Exception e) { MessageBox.Show(e.Message, Title); }
        }
        return 0;
    }

    static int Install(string tmp, out string output)
    {
        Directory.CreateDirectory(tmp);
        string zip = Path.Combine(tmp, "payload.zip");
        using (var src = Assembly.GetExecutingAssembly().GetManifestResourceStream("payload.zip"))
        using (var dst = File.Create(zip))
        {
            if (src == null) throw new InvalidOperationException("this Setup is damaged (no payload)");
            src.CopyTo(dst);
        }
        string root = Path.Combine(tmp, "files");
        ZipFile.ExtractToDirectory(zip, root);
        string[] dirs = Directory.GetDirectories(root, "TubeFab-*");
        if (dirs.Length != 1) throw new InvalidOperationException("this Setup is damaged (bad payload)");
        string ps1 = Path.Combine(dirs[0], "install.ps1");

        var psi = new ProcessStartInfo(
            Path.Combine(Environment.SystemDirectory, "WindowsPowerShell", "v1.0", "powershell.exe"),
            "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File \"" + ps1 + "\" -Quiet");
        psi.UseShellExecute = false;
        psi.CreateNoWindow = true;
        psi.RedirectStandardOutput = true;
        psi.RedirectStandardError = true;
        using (var p = Process.Start(psi))
        {
            var err = p.StandardError.ReadToEndAsync();
            string o = p.StandardOutput.ReadToEnd();
            p.WaitForExit();
            output = o + err.Result;
            return p.ExitCode;
        }
    }
}
