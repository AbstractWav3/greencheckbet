using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Threading;
using System.Windows.Forms;

namespace GreenCheckProps
{
    static class Program
    {
        static bool IsRealExecutable(string path)
        {
            try
            {
                if (string.IsNullOrEmpty(path) || !File.Exists(path)) return false;
                // Skip 0-byte Microsoft Store WindowsApps alias stubs!
                var fi = new FileInfo(path);
                if (fi.Length <= 0) return false;
                if (path.IndexOf("WindowsApps", StringComparison.OrdinalIgnoreCase) >= 0) return false;
                return true;
            }
            catch { return false; }
        }

        static string FindPython(string baseDir)
        {
            var candidates = new List<string>();

            // 1. Bundled portable Python inside app folder (if present)
            candidates.Add(Path.Combine(baseDir, "python", "pythonw.exe"));
            candidates.Add(Path.Combine(baseDir, "python", "python.exe"));
            candidates.Add(Path.Combine(baseDir, "runtime", "pythonw.exe"));
            candidates.Add(Path.Combine(baseDir, "runtime", "python.exe"));

            // 2. Known real Python install on this machine
            string localApp = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
            string[] searchRoots = new string[]
            {
                Path.Combine(localApp, "Python"),
                Path.Combine(localApp, "Programs", "Python"),
                @"C:\Program Files",
                @"C:\Python315",
                @"C:\Python314",
                @"C:\Python313",
                @"C:\Python312"
            };

            foreach (string root in searchRoots)
            {
                if (!Directory.Exists(root)) continue;
                try
                {
                    foreach (string exe in new[] { "pythonw.exe", "python.exe" })
                    {
                        string direct = Path.Combine(root, exe);
                        if (IsRealExecutable(direct)) candidates.Add(direct);
                    }
                    foreach (string sub in Directory.GetDirectories(root))
                    {
                        if (Path.GetFileName(sub).IndexOf("Python", StringComparison.OrdinalIgnoreCase) < 0 &&
                            !root.EndsWith("Python", StringComparison.OrdinalIgnoreCase))
                            continue;
                        foreach (string exe in new[] { "pythonw.exe", "python.exe" })
                        {
                            string p = Path.Combine(sub, exe);
                            if (IsRealExecutable(p)) candidates.Add(p);
                        }
                    }
                }
                catch { }
            }

            foreach (string c in candidates)
            {
                if (IsRealExecutable(c)) return c;
            }

            // 3. Fallback: search PATH skipping WindowsApps stubs
            string pathEnv = Environment.GetEnvironmentVariable("PATH") ?? "";
            foreach (string dir in pathEnv.Split(';'))
            {
                string d = dir.Trim();
                if (string.IsNullOrEmpty(d)) continue;
                if (d.IndexOf("WindowsApps", StringComparison.OrdinalIgnoreCase) >= 0) continue;
                foreach (string exe in new[] { "pythonw.exe", "python.exe" })
                {
                    string p = Path.Combine(d, exe);
                    if (IsRealExecutable(p)) return p;
                }
            }
            return null;
        }

        [STAThread]
        static void Main()
        {
            string baseDir = AppDomain.CurrentDomain.BaseDirectory;
            string appPy = Path.Combine(baseDir, "app.py");
            // If the .exe was copied to Downloads/Desktop by itself, automatically find the installed project folder!
            if (!File.Exists(appPy))
            {
                string defaultDir = Path.Combine(
                    Environment.GetFolderPath(Environment.SpecialFolder.UserProfile),
                    ".gemini", "antigravity", "scratch", "nba-prop-model"
                );
                string fallbackApp = Path.Combine(defaultDir, "app.py");
                if (File.Exists(fallbackApp))
                {
                    baseDir = defaultDir;
                    appPy = fallbackApp;
                }
            }
            if (!File.Exists(appPy))
            {
                MessageBox.Show(
                    "Could not find app.py next to GreenCheckProps.exe or in:\n" + baseDir,
                    "GreenCheck Props",
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Error
                );
                return;
            }

            string pyExe = FindPython(baseDir);
            if (pyExe == null)
            {
                MessageBox.Show(
                    "No working Python 3 runtime was found.\nInstall Python 3 from python.org or place a bundled Python folder inside:\n" + Path.Combine(baseDir, "python"),
                    "GreenCheck Props",
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Error
                );
                return;
            }

            try
            {
                var psi = new ProcessStartInfo
                {
                    FileName = pyExe,
                    Arguments = "\"" + appPy + "\"",
                    WorkingDirectory = baseDir,
                    UseShellExecute = false,
                    CreateNoWindow = true,
                    WindowStyle = ProcessWindowStyle.Hidden
                };
                var proc = Process.Start(psi);
                if (proc == null)
                {
                    MessageBox.Show("Failed to start " + pyExe, "GreenCheck Props", MessageBoxButtons.OK, MessageBoxIcon.Error);
                    return;
                }
                // Wait briefly to catch immediate startup failures cleanly
                Thread.Sleep(600);
                if (proc.HasExited && proc.ExitCode != 0)
                {
                    string logPath = Path.Combine(baseDir, ".app_error.log");
                    string tail = File.Exists(logPath) ? File.ReadAllText(logPath) : "";
                    if (tail.Length > 600) tail = tail.Substring(tail.Length - 600);
                    MessageBox.Show(
                        "GreenCheck Props exited unexpectedly (code " + proc.ExitCode + ").\nPython: " + pyExe + "\n\n" + tail,
                        "GreenCheck Props",
                        MessageBoxButtons.OK,
                        MessageBoxIcon.Error
                    );
                }
            }
            catch (Exception ex)
            {
                MessageBox.Show(
                    "Could not launch Python runtime:\n" + pyExe + "\n\nDetails: " + ex.Message,
                    "GreenCheck Props",
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Error
                );
            }
        }
    }
}
