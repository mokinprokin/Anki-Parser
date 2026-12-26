using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.IO.Compression;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Threading;
using System.Windows.Forms;
using Microsoft.Win32;

[assembly: AssemblyTitle("Anki Agent Setup")]
[assembly: AssemblyDescription("Installer for Anki Clipboard Agent")]
[assembly: AssemblyProduct("Anki Agent")]
[assembly: AssemblyVersion("0.1.0.0")]
[assembly: AssemblyFileVersion("0.1.0.0")]

namespace AnkiAgentSetup
{
    internal static class AppConstants
    {
        public const string AppName = "Anki Agent";
        public const string AppVersion = "0.1.0";
        public const string Publisher = "AnkiParser";
        public const string WorkerExeName = "AnkiClipboardAgent.exe";
        public const string UninstallerExeName = "Uninstall.exe";
        public const string LegacyVbsName = "AnkiClipboardAgent.vbs";
        public const string RunRegPath = @"Software\Microsoft\Windows\CurrentVersion\Run";
        public const string RunRegValue = "AnkiClipboardAgent";
        public const string UninstallRegPath = @"Software\Microsoft\Windows\CurrentVersion\Uninstall\Anki Agent";
        public const string ResourceName = "AnkiAgentSetup.payload.zip";

        public static string DefaultInstallDir
        {
            get
            {
                string localAppData = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
                return Path.Combine(localAppData, "Programs", AppName);
            }
        }

        public static string StartMenuShortcutPath
        {
            get
            {
                string programs = Environment.GetFolderPath(Environment.SpecialFolder.Programs);
                return Path.Combine(programs, AppName + ".lnk");
            }
        }

        public static string LegacyStartupVbsPath
        {
            get
            {
                string startup = Environment.GetFolderPath(Environment.SpecialFolder.Startup);
                return Path.Combine(startup, LegacyVbsName);
            }
        }
    }

    internal static class Program
    {
        [STAThread]
        private static int Main(string[] args)
        {
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);

            bool uninstallMode = false;
            for (int i = 0; i < args.Length; i++)
            {
                if (string.Equals(args[i], "--uninstall", StringComparison.OrdinalIgnoreCase) ||
                    string.Equals(args[i], "/uninstall", StringComparison.OrdinalIgnoreCase))
                {
                    uninstallMode = true;
                    break;
                }
            }

            if (uninstallMode)
            {
                return RunUninstallFlow();
            }

            Application.Run(new SetupForm());
            return 0;
        }

        public static void StopRunningWorkers()
        {
            string procName = Path.GetFileNameWithoutExtension(AppConstants.WorkerExeName);
            Process[] processes = Process.GetProcessesByName(procName);
            foreach (Process proc in processes)
            {
                try
                {
                    proc.CloseMainWindow();
                    if (!proc.WaitForExit(1500))
                    {
                        proc.Kill();
                        proc.WaitForExit(3000);
                    }
                }
                catch
                {
                    // Process may have already exited.
                }
                finally
                {
                    proc.Dispose();
                }
            }
        }

        public static void SetAutostart(string workerExePath, bool enable)
        {
            using (RegistryKey key = Registry.CurrentUser.OpenSubKey(AppConstants.RunRegPath, true))
            {
                if (key == null)
                {
                    return;
                }
                if (enable)
                {
                    key.SetValue(AppConstants.RunRegValue, "\"" + workerExePath + "\"", RegistryValueKind.String);
                }
                else
                {
                    key.DeleteValue(AppConstants.RunRegValue, false);
                }
            }
        }

        public static void RemoveLegacyStartupScript()
        {
            string legacyPath = AppConstants.LegacyStartupVbsPath;
            if (File.Exists(legacyPath))
            {
                try
                {
                    File.Delete(legacyPath);
                }
                catch
                {
                    // Non-fatal if locked or missing permission.
                }
            }
        }

        public static void CreateStartMenuShortcut(string targetExePath, string workingDir)
        {
            Type shellType = Type.GetTypeFromProgID("WScript.Shell");
            if (shellType == null)
            {
                return;
            }

            object shell = Activator.CreateInstance(shellType);
            object shortcut = null;
            try
            {
                shortcut = shellType.InvokeMember(
                    "CreateShortcut",
                    BindingFlags.InvokeMethod,
                    null,
                    shell,
                    new object[] { AppConstants.StartMenuShortcutPath }
                );
                Type scType = shortcut.GetType();
                scType.InvokeMember("TargetPath", BindingFlags.SetProperty, null, shortcut, new object[] { targetExePath });
                scType.InvokeMember("WorkingDirectory", BindingFlags.SetProperty, null, shortcut, new object[] { workingDir });
                scType.InvokeMember("Description", BindingFlags.SetProperty, null, shortcut, new object[] { "Anki Clipboard Agent" });
                scType.InvokeMember("IconLocation", BindingFlags.SetProperty, null, shortcut, new object[] { targetExePath + ",0" });
                scType.InvokeMember("Save", BindingFlags.InvokeMethod, null, shortcut, null);
            }
            finally
            {
                if (shortcut != null)
                {
                    Marshal.FinalReleaseComObject(shortcut);
                }
                Marshal.FinalReleaseComObject(shell);
            }
        }

        public static void RegisterUninstaller(string installDir, string uninstallerPath, string workerExePath)
        {
            using (RegistryKey key = Registry.CurrentUser.CreateSubKey(AppConstants.UninstallRegPath))
            {
                if (key == null)
                {
                    return;
                }
                key.SetValue("DisplayName", AppConstants.AppName, RegistryValueKind.String);
                key.SetValue("DisplayVersion", AppConstants.AppVersion, RegistryValueKind.String);
                key.SetValue("Publisher", AppConstants.Publisher, RegistryValueKind.String);
                key.SetValue("InstallLocation", installDir, RegistryValueKind.String);
                key.SetValue("DisplayIcon", workerExePath + ",0", RegistryValueKind.String);
                key.SetValue("UninstallString", "\"" + uninstallerPath + "\" --uninstall", RegistryValueKind.String);
                key.SetValue("NoModify", 1, RegistryValueKind.DWord);
                key.SetValue("NoRepair", 1, RegistryValueKind.DWord);
            }
        }

        private static int RunUninstallFlow()
        {
            DialogResult confirm = MessageBox.Show(
                "Remove " + AppConstants.AppName + " from this computer?\n\n" +
                "This stops the background worker, removes the autostart entry, Start Menu shortcut, and installed files.",
                AppConstants.AppName + " Uninstall",
                MessageBoxButtons.YesNo,
                MessageBoxIcon.Question
            );
            if (confirm != DialogResult.Yes)
            {
                return 0;
            }

            try
            {
                StopRunningWorkers();
                SetAutostart("", false);
                RemoveLegacyStartupScript();

                string shortcut = AppConstants.StartMenuShortcutPath;
                if (File.Exists(shortcut))
                {
                    File.Delete(shortcut);
                }

                string installDir = Path.GetDirectoryName(Application.ExecutablePath);
                using (RegistryKey key = Registry.CurrentUser.OpenSubKey(AppConstants.UninstallRegPath, false))
                {
                    if (key != null)
                    {
                        object loc = key.GetValue("InstallLocation");
                        if (loc is string && !string.IsNullOrWhiteSpace((string)loc))
                        {
                            installDir = (string)loc;
                        }
                    }
                }
                Registry.CurrentUser.DeleteSubKeyTree(AppConstants.UninstallRegPath, false);

                if (!string.IsNullOrEmpty(installDir) && Directory.Exists(installDir))
                {
                    ProcessStartInfo psi = new ProcessStartInfo();
                    psi.FileName = "cmd.exe";
                    psi.Arguments = "/c ping 127.0.0.1 -n 3 > nul & rmdir /s /q \"" + installDir + "\"";
                    psi.WindowStyle = ProcessWindowStyle.Hidden;
                    psi.CreateNoWindow = true;
                    Process.Start(psi);
                }

                MessageBox.Show(
                    AppConstants.AppName + " has been uninstalled.",
                    AppConstants.AppName + " Uninstall",
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Information
                );
                return 0;
            }
            catch (Exception ex)
            {
                MessageBox.Show(
                    "Uninstall encountered an error:\n" + ex.Message,
                    AppConstants.AppName + " Uninstall",
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Error
                );
                return 1;
            }
        }
    }

    internal sealed class SetupForm : Form
    {
        private readonly TextBox _installDirBox;
        private readonly Button _browseButton;
        private readonly CheckBox _autostartCheck;
        private readonly CheckBox _shortcutCheck;
        private readonly CheckBox _launchCheck;
        private readonly Label _statusLabel;
        private readonly ProgressBar _progressBar;
        private readonly Button _installButton;
        private readonly Button _cancelButton;

        public SetupForm()
        {
            Text = AppConstants.AppName + " Setup";
            ClientSize = new Size(500, 355);
            FormBorderStyle = FormBorderStyle.FixedDialog;
            MaximizeBox = false;
            MinimizeBox = true;
            StartPosition = FormStartPosition.CenterScreen;
            Font = new Font("Segoe UI", 9.5f, FontStyle.Regular);
            BackColor = Color.White;

            Panel header = new Panel();
            header.Dock = DockStyle.Top;
            header.Height = 76;
            header.BackColor = Color.FromArgb(24, 90, 157);

            Label title = new Label();
            title.Text = AppConstants.AppName + "  v" + AppConstants.AppVersion;
            title.ForeColor = Color.White;
            title.Font = new Font("Segoe UI", 16f, FontStyle.Bold);
            title.Location = new Point(22, 14);
            title.AutoSize = true;

            Label subtitle = new Label();
            subtitle.Text = "Background clipboard watcher for AnkiConnect";
            subtitle.ForeColor = Color.FromArgb(220, 235, 250);
            subtitle.Font = new Font("Segoe UI", 9.5f, FontStyle.Regular);
            subtitle.Location = new Point(24, 46);
            subtitle.AutoSize = true;

            header.Controls.Add(title);
            header.Controls.Add(subtitle);

            Label dirLabel = new Label();
            dirLabel.Text = "Installation folder (no administrator rights required):";
            dirLabel.Location = new Point(22, 92);
            dirLabel.AutoSize = true;

            _installDirBox = new TextBox();
            _installDirBox.Location = new Point(24, 116);
            _installDirBox.Size = new Size(368, 25);
            _installDirBox.Text = AppConstants.DefaultInstallDir;

            _browseButton = new Button();
            _browseButton.Text = "Browse...";
            _browseButton.Location = new Point(398, 115);
            _browseButton.Size = new Size(80, 27);
            _browseButton.Click += OnBrowseClick;

            _autostartCheck = new CheckBox();
            _autostartCheck.Text = "Allow " + AppConstants.AppName + " to start automatically with Windows";
            _autostartCheck.Location = new Point(24, 160);
            _autostartCheck.Size = new Size(450, 24);
            _autostartCheck.Checked = false;

            _shortcutCheck = new CheckBox();
            _shortcutCheck.Text = "Create Start Menu shortcut";
            _shortcutCheck.Location = new Point(24, 190);
            _shortcutCheck.Size = new Size(450, 24);
            _shortcutCheck.Checked = true;

            _launchCheck = new CheckBox();
            _launchCheck.Text = "Launch " + AppConstants.AppName + " right after installation";
            _launchCheck.Location = new Point(24, 220);
            _launchCheck.Size = new Size(450, 24);
            _launchCheck.Checked = true;

            _statusLabel = new Label();
            _statusLabel.Text = "Ready to install. You can uninstall anytime from Windows Settings > Apps.";
            _statusLabel.ForeColor = Color.FromArgb(80, 80, 80);
            _statusLabel.Location = new Point(24, 258);
            _statusLabel.Size = new Size(454, 20);

            _progressBar = new ProgressBar();
            _progressBar.Location = new Point(24, 282);
            _progressBar.Size = new Size(454, 18);
            _progressBar.Style = ProgressBarStyle.Continuous;
            _progressBar.Minimum = 0;
            _progressBar.Maximum = 100;

            _installButton = new Button();
            _installButton.Text = "Install";
            _installButton.Location = new Point(296, 312);
            _installButton.Size = new Size(88, 30);
            _installButton.Click += OnInstallClick;

            _cancelButton = new Button();
            _cancelButton.Text = "Cancel";
            _cancelButton.Location = new Point(390, 312);
            _cancelButton.Size = new Size(88, 30);
            _cancelButton.Click += delegate { Close(); };

            Controls.Add(header);
            Controls.Add(dirLabel);
            Controls.Add(_installDirBox);
            Controls.Add(_browseButton);
            Controls.Add(_autostartCheck);
            Controls.Add(_shortcutCheck);
            Controls.Add(_launchCheck);
            Controls.Add(_statusLabel);
            Controls.Add(_progressBar);
            Controls.Add(_installButton);
            Controls.Add(_cancelButton);

            AcceptButton = _installButton;
            CancelButton = _cancelButton;
        }

        private void OnBrowseClick(object sender, EventArgs e)
        {
            using (FolderBrowserDialog dialog = new FolderBrowserDialog())
            {
                dialog.Description = "Choose installation folder for " + AppConstants.AppName;
                dialog.SelectedPath = _installDirBox.Text;
                if (dialog.ShowDialog(this) == DialogResult.OK)
                {
                    _installDirBox.Text = Path.Combine(dialog.SelectedPath, AppConstants.AppName);
                }
            }
        }

        private void SetControlsEnabled(bool enabled)
        {
            _installDirBox.Enabled = enabled;
            _browseButton.Enabled = enabled;
            _autostartCheck.Enabled = enabled;
            _shortcutCheck.Enabled = enabled;
            _launchCheck.Enabled = enabled;
            _installButton.Enabled = enabled;
            _cancelButton.Enabled = enabled;
        }

        private void ReportProgress(int percent, string message)
        {
            if (InvokeRequired)
            {
                BeginInvoke((MethodInvoker)delegate
                {
                    _progressBar.Value = Math.Max(0, Math.Min(100, percent));
                    _statusLabel.Text = message;
                });
                return;
            }
            _progressBar.Value = Math.Max(0, Math.Min(100, percent));
            _statusLabel.Text = message;
        }

        private void OnInstallClick(object sender, EventArgs e)
        {
            string installDir = _installDirBox.Text.Trim();
            if (string.IsNullOrEmpty(installDir))
            {
                MessageBox.Show(this, "Please select a valid installation folder.", AppConstants.AppName + " Setup", MessageBoxButtons.OK, MessageBoxIcon.Warning);
                return;
            }

            bool enableAutostart = _autostartCheck.Checked;
            bool createShortcut = _shortcutCheck.Checked;
            bool launchAfter = _launchCheck.Checked;

            SetControlsEnabled(false);

            Thread worker = new Thread((ThreadStart)delegate
            {
                try
                {
                    PerformInstall(installDir, enableAutostart, createShortcut, launchAfter);
                    BeginInvoke((MethodInvoker)delegate
                    {
                        ReportProgress(100, "Installation complete.");
                        string autostartNote = enableAutostart
                            ? "Windows autostart: ENABLED"
                            : "Windows autostart: disabled";
                        MessageBox.Show(
                            this,
                            AppConstants.AppName + " has been installed successfully!\n\n" +
                            "Folder: " + installDir + "\n" +
                            autostartNote + "\n\n" +
                            "Make sure Anki Desktop + AnkiConnect are running when importing cards.",
                            AppConstants.AppName + " Setup",
                            MessageBoxButtons.OK,
                            MessageBoxIcon.Information
                        );
                        Close();
                    });
                }
                catch (Exception ex)
                {
                    BeginInvoke((MethodInvoker)delegate
                    {
                        SetControlsEnabled(true);
                        ReportProgress(0, "Installation failed.");
                        MessageBox.Show(
                            this,
                            "Installation failed:\n" + ex.Message,
                            AppConstants.AppName + " Setup",
                            MessageBoxButtons.OK,
                            MessageBoxIcon.Error
                        );
                    });
                }
            });
            worker.IsBackground = true;
            worker.Start();
        }

        private void PerformInstall(string installDir, bool enableAutostart, bool createShortcut, bool launchAfter)
        {
            ReportProgress(10, "Stopping any running instance...");
            Program.StopRunningWorkers();

            ReportProgress(25, "Preparing installation folder...");
            Directory.CreateDirectory(installDir);

            // Clean old PyInstaller runtime directory before extracting updated build.
            string oldInternal = Path.Combine(installDir, "_internal");
            if (Directory.Exists(oldInternal))
            {
                Directory.Delete(oldInternal, true);
            }

            string tempZip = Path.Combine(Path.GetTempPath(), "AnkiAgent_payload_" + Guid.NewGuid().ToString("N") + ".zip");
            try
            {
                ReportProgress(45, "Extracting application files...");
                using (Stream resourceStream = Assembly.GetExecutingAssembly().GetManifestResourceStream(AppConstants.ResourceName))
                {
                    if (resourceStream == null)
                    {
                        throw new InvalidOperationException("Embedded payload archive is missing from setup executable.");
                    }
                    using (FileStream fileStream = File.Create(tempZip))
                    {
                        resourceStream.CopyTo(fileStream);
                    }
                }

                using (ZipArchive archive = ZipFile.OpenRead(tempZip))
                {
                    string fullDest = Path.GetFullPath(installDir);
                    if (!fullDest.EndsWith(Path.DirectorySeparatorChar.ToString(), StringComparison.Ordinal))
                    {
                        fullDest += Path.DirectorySeparatorChar;
                    }

                    foreach (ZipArchiveEntry entry in archive.Entries)
                    {
                        string destPath = Path.GetFullPath(Path.Combine(installDir, entry.FullName));
                        if (!destPath.StartsWith(fullDest, StringComparison.OrdinalIgnoreCase))
                        {
                            throw new InvalidDataException("Unsafe path in payload archive: " + entry.FullName);
                        }

                        if (string.IsNullOrEmpty(entry.Name))
                        {
                            Directory.CreateDirectory(destPath);
                            continue;
                        }

                        Directory.CreateDirectory(Path.GetDirectoryName(destPath));
                        entry.ExtractToFile(destPath, true);
                    }
                }
            }
            finally
            {
                if (File.Exists(tempZip))
                {
                    File.Delete(tempZip);
                }
            }

            string workerExePath = Path.Combine(installDir, AppConstants.WorkerExeName);
            string uninstallerPath = Path.Combine(installDir, AppConstants.UninstallerExeName);

            ReportProgress(75, "Copying uninstaller...");
            string selfExe = Application.ExecutablePath;
            if (!string.Equals(Path.GetFullPath(selfExe), Path.GetFullPath(uninstallerPath), StringComparison.OrdinalIgnoreCase))
            {
                File.Copy(selfExe, uninstallerPath, true);
            }

            ReportProgress(85, "Applying startup and shortcut settings...");
            if (enableAutostart)
            {
                // Remove old VBS startup entry so both launchers never compete.
                Program.RemoveLegacyStartupScript();
            }
            Program.SetAutostart(workerExePath, enableAutostart);

            if (createShortcut)
            {
                Program.CreateStartMenuShortcut(workerExePath, installDir);
            }

            Program.RegisterUninstaller(installDir, uninstallerPath, workerExePath);

            if (launchAfter && File.Exists(workerExePath))
            {
                ReportProgress(95, "Launching " + AppConstants.AppName + "...");
                ProcessStartInfo psi = new ProcessStartInfo();
                psi.FileName = workerExePath;
                psi.WorkingDirectory = installDir;
                psi.UseShellExecute = false;
                Process.Start(psi);
            }
        }
    }
}
