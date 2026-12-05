// Programma di installazione (e di disinstallazione) di livetrade-cod.
//
// Non contiene il programma: scarica i file dal repository del progetto, crea l'ambiente Python con
// install.bat, mette i collegamenti nel menu Start e sul desktop e registra il programma tra le app di
// Windows, cosi' si disinstalla da Impostazioni > App. Installa nella cartella dell'utente: non chiede
// i permessi di amministratore. Gli aggiornamenti successivi li fa il programma stesso (pulsante AGGIORNA).
//
// Si compila con il compilatore C# incluso in Windows: vedi installer\build.bat.
//
// Opzioni da riga di comando:
//   /silent            nessuna finestra; il resoconto va in %TEMP%\livetrade-cod-setup.log
//   /dir <cartella>    dove installare (predefinita: %LOCALAPPDATA%\Programs\livetrade-cod)
//   /source <cartella> prende i file da una cartella locale invece di scaricarli
//   /nodesktop         niente collegamento sul desktop
//   /uninstall         disinstalla; con /keepdata conserva registro e impostazioni
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Globalization;
using System.IO;
using System.IO.Compression;
using System.Net;
using System.Reflection;
using System.Text.RegularExpressions;
using System.Threading;
using System.Windows.Forms;
using Microsoft.Win32;

// Metadati dell'eseguibile (Proprieta' > Dettagli). La versione la scrive installer\build.bat da version.json.
[assembly: AssemblyTitle("livetrade-cod setup")]
[assembly: AssemblyProduct("livetrade-cod")]
[assembly: AssemblyDescription("Installer for livetrade-cod, real-time translation of in-game voice chat")]
[assembly: AssemblyCompany("livetrade-cod open source project")]
[assembly: AssemblyCopyright("Apache-2.0")]

static class Setup
{
    const string App = "livetrade-cod";
    const string ZipUrl = "https://codeload.github.com/obiettivosalute/Live-team-translation-in-gaming-cod-warzone/zip/refs/heads/main";
    const string PrivacyUrl = "https://github.com/obiettivosalute/Live-team-translation-in-gaming-cod-warzone/blob/main/PRIVACY.md";
    const string UninstallKey = @"Software\Microsoft\Windows\CurrentVersion\Uninstall\livetrade-cod";
    const string Launcher = "Avvia livetrade-cod.exe";
    const string Uninstaller = "Disinstalla livetrade-cod.exe";
    // Mai sovrascritti ne' copiati da un'altra cartella: sono dell'utente.
    static readonly string[] UserFiles = { "config.toml", "impostazioni.json", @"frasari\personale.toml", ".versione-dati" };
    static readonly string[] UserDirs = { "registro", "contributi" };
    static readonly string[] SkipDirs = { ".venv", ".git", "registro", "contributi", "__pycache__", "voce_cache",
                                          ".pytest_cache", "node_modules", ".wrangler", "dist" };

    static readonly bool Italian = CultureInfo.CurrentUICulture.TwoLetterISOLanguageName == "it";
    static readonly string LogPath = Path.Combine(Path.GetTempPath(), "livetrade-cod-setup.log");
    static Action<string> Echo = null;   // dove mostrare le righe del resoconto, oltre al file

    static string T(string it, string en) { return Italian ? it : en; }

    public static string DefaultDir()
    {
        return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Programs", App);
    }

    static void Log(string line)
    {
        if (line == null) return;
        try { File.AppendAllText(LogPath, line + Environment.NewLine); } catch (Exception) { }
        if (Echo != null) Echo(line);
    }

    [STAThread]
    static int Main(string[] args)
    {
        bool silent = false, uninstall = false, stage2 = false, keep = false, desktop = true;
        string dir = null, source = null;
        for (int i = 0; i < args.Length; i++)
        {
            string a = args[i].ToLowerInvariant();
            if (a == "/silent") silent = true;
            else if (a == "/uninstall") uninstall = true;
            else if (a == "/stage2") stage2 = true;
            else if (a == "/keepdata") keep = true;
            else if (a == "/nodesktop") desktop = false;
            else if (a == "/dir" && i + 1 < args.Length) dir = args[++i];
            else if (a == "/source" && i + 1 < args.Length) source = args[++i];
        }
        try { File.WriteAllText(LogPath, App + " setup " + DateTime.Now.ToString("s") + Environment.NewLine); } catch (Exception) { }
        Application.EnableVisualStyles();
        if (uninstall) return Uninstall(dir, silent, keep, stage2);
        if (silent)
        {
            try { Install(dir ?? DefaultDir(), source, desktop); return 0; }
            catch (Exception exc) { Log("ERRORE: " + exc.Message); return 1; }
        }
        Application.Run(new InstallForm(dir ?? DefaultDir(), source));
        return 0;
    }

    // ---- installazione -------------------------------------------------------------------------

    public static void Install(string dir, string source, bool desktop)
    {
        dir = Path.GetFullPath(dir);
        if (Directory.Exists(Path.Combine(dir, ".git")))
            throw new Exception(T("Quella è una cartella di sviluppo (contiene .git): scegline un'altra.",
                                  "That is a development folder (it contains .git): choose another one."));
        Directory.CreateDirectory(dir);
        Log(T("Cartella di installazione: ", "Install folder: ") + dir);
        if (source != null)
        {
            Log(T("Copio i file da ", "Copying files from ") + source);
            Log(CopyTree(Path.GetFullPath(source), dir, "") + T(" file copiati.", " files copied."));
        }
        else
        {
            Log(T("Scarico il programma dal sito del progetto…", "Downloading the program from the project site…"));
            string zip = Path.Combine(Path.GetTempPath(), "livetrade-cod-main.zip");
            ServicePointManager.SecurityProtocol = (SecurityProtocolType)3072;   // TLS 1.2
            using (WebClient web = new WebClient())
            {
                web.Headers.Add("User-Agent", "livetrade-cod-setup");
                web.DownloadFile(ZipUrl, zip);
            }
            Log(Extract(zip, dir) + T(" file estratti.", " files extracted."));
            try { File.Delete(zip); } catch (Exception) { }
        }
        if (!File.Exists(Path.Combine(dir, "install.bat")))
            throw new Exception(T("File del programma non trovati dopo la copia.", "Program files not found after copying."));

        Log(T("Preparo Python e le librerie: può volerci qualche minuto…", "Setting up Python and libraries: this may take a few minutes…"));
        int code = RunBat(dir);
        if (code == 3)   // Python appena installato da winget: serve il PATH nuovo
        {
            RefreshPath();
            code = RunBat(dir);
        }
        if (code != 0)
            throw new Exception(T("Preparazione dell'ambiente Python non riuscita (codice " + code + "). Il resoconto è in ",
                                  "Setting up the Python environment failed (code " + code + "). The log is in ") + LogPath);

        string self = Assembly.GetExecutingAssembly().Location;
        string un = Path.Combine(dir, Uninstaller);
        if (!string.Equals(self, un, StringComparison.OrdinalIgnoreCase)) File.Copy(self, un, true);

        string target = Path.Combine(dir, Launcher), arguments = "";
        if (!File.Exists(target))
        {
            target = Path.Combine(dir, @".venv\Scripts\pythonw.exe");
            arguments = "-m livetrade_cod gui";
        }
        string icon = Path.Combine(dir, @"launcher\livetrade-cod.ico");
        Shortcut(StartMenuLink(), target, arguments, dir, icon);
        if (desktop) Shortcut(DesktopLink(), target, arguments, dir, icon);
        Register(dir, un, icon);
        Log(T("Installazione completata.", "Installation complete."));
    }

    static bool IsUserFile(string relative)
    {
        foreach (string f in UserFiles)
            if (string.Equals(relative, f, StringComparison.OrdinalIgnoreCase)) return true;
        return false;
    }

    static int CopyTree(string from, string to, string relative)
    {
        int count = 0;
        Directory.CreateDirectory(Path.Combine(to, relative));
        foreach (string file in Directory.GetFiles(Path.Combine(from, relative)))
        {
            string name = Path.GetFileName(file), rel = Path.Combine(relative, name);
            string ext = Path.GetExtension(name).ToLowerInvariant();
            if (IsUserFile(rel) || ext == ".exe" || ext == ".pyc" || ext == ".jsonl" || ext == ".csv" || ext == ".png" && relative == "")
                continue;
            File.Copy(file, Path.Combine(to, rel), true);
            count++;
        }
        foreach (string sub in Directory.GetDirectories(Path.Combine(from, relative)))
        {
            string name = Path.GetFileName(sub);
            if (Array.IndexOf(SkipDirs, name) >= 0) continue;
            count += CopyTree(from, to, Path.Combine(relative, name));
        }
        return count;
    }

    static int Extract(string zip, string dir)
    {
        int count = 0;
        string root = Path.GetFullPath(dir).TrimEnd('\\') + "\\";
        using (ZipArchive archive = ZipFile.OpenRead(zip))
        {
            foreach (ZipArchiveEntry entry in archive.Entries)
            {
                int cut = entry.FullName.IndexOf('/');   // via la cartella di testa dell'archivio
                if (cut < 0 || entry.FullName.EndsWith("/")) continue;
                string rel = entry.FullName.Substring(cut + 1).Replace('/', '\\');
                if (rel.Length == 0) continue;
                string target = Path.GetFullPath(Path.Combine(dir, rel));
                if (!target.StartsWith(root, StringComparison.OrdinalIgnoreCase)) continue;   // mai fuori dalla cartella
                if (IsUserFile(rel) && File.Exists(target)) continue;
                Directory.CreateDirectory(Path.GetDirectoryName(target));
                entry.ExtractToFile(target, true);
                count++;
            }
        }
        return count;
    }

    static int RunBat(string dir)
    {
        ProcessStartInfo start = new ProcessStartInfo("cmd.exe", "/c \"\"" + Path.Combine(dir, "install.bat") + "\" /quiet /nolink\"");
        start.WorkingDirectory = dir;
        start.UseShellExecute = false;
        start.CreateNoWindow = true;
        start.RedirectStandardOutput = true;
        start.RedirectStandardError = true;
        start.RedirectStandardInput = true;
        using (Process p = new Process())
        {
            p.StartInfo = start;
            p.OutputDataReceived += delegate(object s, DataReceivedEventArgs e) { Log(e.Data); };
            p.ErrorDataReceived += delegate(object s, DataReceivedEventArgs e) { Log(e.Data); };
            p.Start();
            p.StandardInput.Close();
            p.BeginOutputReadLine();
            p.BeginErrorReadLine();
            p.WaitForExit();
            return p.ExitCode;
        }
    }

    static void RefreshPath()
    {
        string machine = "", user = "";
        using (RegistryKey k = Registry.LocalMachine.OpenSubKey(@"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"))
            if (k != null) machine = Convert.ToString(k.GetValue("Path", ""));
        using (RegistryKey k = Registry.CurrentUser.OpenSubKey("Environment"))
            if (k != null) user = Convert.ToString(k.GetValue("Path", ""));
        Environment.SetEnvironmentVariable("PATH", machine.TrimEnd(';') + ";" + user);
    }

    static string StartMenuLink()
    {
        return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Programs), App + ".lnk");
    }

    static string DesktopLink()
    {
        return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory), App + ".lnk");
    }

    static object OpenShortcut(string link, out Type type)
    {
        Type shellType = Type.GetTypeFromProgID("WScript.Shell");
        object shell = Activator.CreateInstance(shellType);
        object s = shellType.InvokeMember("CreateShortcut", BindingFlags.InvokeMethod, null, shell, new object[] { link });
        type = s.GetType();
        return s;
    }

    static void Shortcut(string link, string target, string arguments, string dir, string icon)
    {
        Type t;
        object s = OpenShortcut(link, out t);
        t.InvokeMember("TargetPath", BindingFlags.SetProperty, null, s, new object[] { target });
        t.InvokeMember("Arguments", BindingFlags.SetProperty, null, s, new object[] { arguments });
        t.InvokeMember("WorkingDirectory", BindingFlags.SetProperty, null, s, new object[] { dir });
        if (File.Exists(icon)) t.InvokeMember("IconLocation", BindingFlags.SetProperty, null, s, new object[] { icon });
        t.InvokeMember("Description", BindingFlags.SetProperty, null, s,
                       new object[] { T("Traduzione live della chat di gioco", "Live translation of game voice chat") });
        t.InvokeMember("Save", BindingFlags.InvokeMethod, null, s, null);
        Log(T("Collegamento creato: ", "Shortcut created: ") + link);
    }

    static string ShortcutWorkDir(string link)
    {
        try
        {
            Type t;
            object s = OpenShortcut(link, out t);
            return Convert.ToString(t.InvokeMember("WorkingDirectory", BindingFlags.GetProperty, null, s, null));
        }
        catch (Exception) { return ""; }
    }

    static string ReadVersion(string dir)
    {
        try
        {
            Match m = Regex.Match(File.ReadAllText(Path.Combine(dir, "version.json")), "\"version\"\\s*:\\s*\"([^\"]+)\"");
            return m.Success ? m.Groups[1].Value : "";
        }
        catch (Exception) { return ""; }
    }

    static void Register(string dir, string uninstaller, string icon)
    {
        using (RegistryKey k = Registry.CurrentUser.CreateSubKey(UninstallKey))
        {
            k.SetValue("DisplayName", App);
            k.SetValue("DisplayVersion", ReadVersion(dir));
            k.SetValue("Publisher", "livetrade-cod (open source)");
            k.SetValue("InstallLocation", dir);
            k.SetValue("DisplayIcon", icon);
            k.SetValue("UninstallString", "\"" + uninstaller + "\" /uninstall");
            k.SetValue("QuietUninstallString", "\"" + uninstaller + "\" /uninstall /silent");
            k.SetValue("URLInfoAbout", "https://github.com/obiettivosalute/Live-team-translation-in-gaming-cod-warzone");
            k.SetValue("NoModify", 1, RegistryValueKind.DWord);
            k.SetValue("NoRepair", 1, RegistryValueKind.DWord);
        }
        Log(T("Programma registrato tra le app di Windows.", "Program registered in Windows apps."));
    }

    public static void Launch(string dir)
    {
        string exe = Path.Combine(dir, Launcher);
        ProcessStartInfo start = File.Exists(exe)
            ? new ProcessStartInfo(exe)
            : new ProcessStartInfo(Path.Combine(dir, @".venv\Scripts\pythonw.exe"), "-m livetrade_cod gui");
        start.WorkingDirectory = dir;
        start.UseShellExecute = false;
        Process.Start(start);
    }

    // ---- disinstallazione ----------------------------------------------------------------------

    static int Uninstall(string dir, bool silent, bool keep, bool stage2)
    {
        if (dir == null)
        {
            using (RegistryKey k = Registry.CurrentUser.OpenSubKey(UninstallKey))
                if (k != null) dir = Convert.ToString(k.GetValue("InstallLocation", ""));
            if (string.IsNullOrEmpty(dir)) dir = AppDomain.CurrentDomain.BaseDirectory;
        }
        dir = Path.GetFullPath(dir).TrimEnd('\\');
        // Si cancella una cartella intera: prima si controlla che sia davvero quella del programma.
        string problem = null;
        if (dir.Length <= 3) problem = "radice del disco";
        else if (!File.Exists(Path.Combine(dir, @"livetrade_cod\__init__.py"))) problem = T("non contiene livetrade-cod", "does not contain livetrade-cod");
        else if (Directory.Exists(Path.Combine(dir, ".git"))) problem = T("è una cartella di sviluppo (contiene .git)", "is a development folder (contains .git)");
        if (problem != null)
        {
            Log("ERRORE: " + dir + ": " + problem);
            if (!silent) MessageBox.Show(dir + "\n" + problem, App, MessageBoxButtons.OK, MessageBoxIcon.Warning);
            return 1;
        }
        if (!stage2)
        {
            if (!silent)
            {
                if (MessageBox.Show(T("Disinstallare livetrade-cod da questa cartella?\n", "Uninstall livetrade-cod from this folder?\n") + dir,
                                    App, MessageBoxButtons.YesNo, MessageBoxIcon.Question) != DialogResult.Yes) return 0;
                keep = MessageBox.Show(T("Vuoi conservare il registro delle sessioni e le tue impostazioni?",
                                         "Do you want to keep the session log and your settings?"),
                                       App, MessageBoxButtons.YesNo, MessageBoxIcon.Question) == DialogResult.Yes;
            }
            // Un programma non puo' cancellare se stesso: il lavoro lo fa una copia nella cartella temporanea.
            string copy = Path.Combine(Path.GetTempPath(), "livetrade-cod-uninstall.exe");
            File.Copy(Assembly.GetExecutingAssembly().Location, copy, true);
            string a = "/uninstall /stage2 /dir \"" + dir + "\"" + (keep ? " /keepdata" : "") + (silent ? " /silent" : "");
            ProcessStartInfo start = new ProcessStartInfo(copy, a);
            start.UseShellExecute = false;
            start.WorkingDirectory = Path.GetTempPath();
            Process.Start(start);
            return 0;
        }
        Thread.Sleep(1500);   // la copia che ci ha lanciato deve essersi chiusa
        try { if (File.Exists(StartMenuLink())) File.Delete(StartMenuLink()); } catch (Exception) { }
        try
        {
            string desk = DesktopLink();   // quello sul desktop si toglie solo se punta a questa installazione
            if (File.Exists(desk) && string.Equals(ShortcutWorkDir(desk).TrimEnd('\\'), dir, StringComparison.OrdinalIgnoreCase))
                File.Delete(desk);
        }
        catch (Exception) { }
        try { Registry.CurrentUser.DeleteSubKeyTree(UninstallKey, false); } catch (Exception) { }
        bool clean = false;
        for (int attempt = 0; attempt < 10 && !clean; attempt++)
        {
            clean = Wipe(dir, "", keep);
            if (!clean) Thread.Sleep(1000);
        }
        if (clean && !keep) { try { Directory.Delete(dir, true); } catch (Exception) { } }
        Log(clean ? "disinstallato: " + dir : "ERRORE: alcuni file non sono stati cancellati in " + dir);
        if (!silent)
            MessageBox.Show(clean
                ? T("livetrade-cod è stato disinstallato.", "livetrade-cod has been uninstalled.")
                  + (keep ? T("\nRegistro e impostazioni sono rimasti in:\n", "\nLog and settings were kept in:\n") + dir : "")
                : T("Alcuni file sono in uso e non sono stati cancellati. Chiudi il programma e cancella a mano:\n",
                    "Some files are in use and were not deleted. Close the program and delete by hand:\n") + dir,
                App, MessageBoxButtons.OK, MessageBoxIcon.Information);
        return clean ? 0 : 1;
    }

    static bool Wipe(string root, string relative, bool keep)
    {
        bool ok = true;
        string here = Path.Combine(root, relative);
        if (!Directory.Exists(here)) return true;
        foreach (string file in Directory.GetFiles(here))
        {
            string rel = Path.Combine(relative, Path.GetFileName(file));
            if (keep && IsUserFile(rel)) continue;
            try { File.SetAttributes(file, FileAttributes.Normal); File.Delete(file); }
            catch (Exception) { ok = false; }
        }
        foreach (string sub in Directory.GetDirectories(here))
        {
            string rel = Path.Combine(relative, Path.GetFileName(sub));
            if (keep && relative == "" && Array.IndexOf(UserDirs, Path.GetFileName(sub)) >= 0) continue;
            if (!Wipe(root, rel, keep)) ok = false;
            try { if (Directory.GetFileSystemEntries(sub).Length == 0) Directory.Delete(sub); } catch (Exception) { ok = false; }
        }
        return ok;
    }

    // ---- finestra ------------------------------------------------------------------------------

    class InstallForm : Form
    {
        readonly TextBox folder = new TextBox();
        readonly CheckBox desktop = new CheckBox();
        readonly Button go = new Button();
        readonly Button browse = new Button();
        readonly TextBox log = new TextBox();
        readonly ProgressBar bar = new ProgressBar();
        readonly string source;

        public InstallForm(string dir, string source)
        {
            this.source = source;
            Text = T("Installazione di livetrade-cod", "livetrade-cod setup");
            ClientSize = new Size(640, 430);
            FormBorderStyle = FormBorderStyle.FixedDialog;
            MaximizeBox = false;
            StartPosition = FormStartPosition.CenterScreen;
            try { Icon = Icon.ExtractAssociatedIcon(Assembly.GetExecutingAssembly().Location); } catch (Exception) { }

            Label intro = new Label();
            intro.SetBounds(16, 12, 608, 66);
            intro.Text = T(
                "Traduzione in tempo reale della chat vocale di gioco. L'installazione scarica il programma e le librerie "
                + "(alcuni gigabyte): serve la connessione a internet e può volerci qualche minuto. Non servono i permessi "
                + "di amministratore. Se Python manca viene installato.",
                "Real-time translation of in-game voice chat. Setup downloads the program and its libraries (a few "
                + "gigabytes): an internet connection is needed and it may take a few minutes. Administrator rights are "
                + "not required. Python is installed if missing.");
            Label where = new Label();
            where.SetBounds(16, 84, 200, 18);
            where.Text = T("Cartella di installazione:", "Install folder:");
            folder.SetBounds(16, 104, 500, 24);
            folder.Text = dir;
            browse.SetBounds(524, 102, 100, 26);
            browse.Text = T("Sfoglia…", "Browse…");
            browse.Click += delegate
            {
                using (FolderBrowserDialog d = new FolderBrowserDialog())
                    if (d.ShowDialog(this) == DialogResult.OK) folder.Text = Path.Combine(d.SelectedPath, App);
            };
            desktop.SetBounds(16, 136, 400, 22);
            desktop.Text = T("Crea un collegamento sul desktop", "Create a desktop shortcut");
            desktop.Checked = true;
            LinkLabel privacy = new LinkLabel();
            privacy.SetBounds(16, 160, 608, 18);
            privacy.Text = T("Privacy: il programma lavora sul tuo PC e non invia niente senza il tuo consenso. Leggi l'informativa.",
                             "Privacy: the program runs on your PC and sends nothing without your consent. Read the policy.");
            privacy.LinkClicked += delegate { try { Process.Start(PrivacyUrl); } catch (Exception) { } };
            log.SetBounds(16, 184, 608, 178);
            log.Multiline = true;
            log.ReadOnly = true;
            log.ScrollBars = ScrollBars.Vertical;
            log.Font = new Font("Consolas", 8.5f);
            bar.SetBounds(16, 372, 470, 24);
            bar.Style = ProgressBarStyle.Blocks;
            go.SetBounds(496, 370, 128, 30);
            go.Text = T("Installa", "Install");
            go.Click += delegate { Start(); };
            Controls.AddRange(new Control[] { intro, where, folder, browse, desktop, privacy, log, bar, go });
            AcceptButton = go;
        }

        void Append(string line)
        {
            if (IsDisposed) return;
            BeginInvoke((MethodInvoker)delegate { log.AppendText(line + Environment.NewLine); });
        }

        void Start()
        {
            string dir = folder.Text.Trim();
            bool link = desktop.Checked;
            if (dir.Length == 0) return;
            go.Enabled = browse.Enabled = folder.Enabled = desktop.Enabled = false;
            bar.Style = ProgressBarStyle.Marquee;
            Echo = Append;
            Thread worker = new Thread(delegate()
            {
                string error = null;
                try { Install(dir, source, link); }
                catch (Exception exc) { error = exc.Message; Log("ERRORE: " + exc.Message); }
                BeginInvoke((MethodInvoker)delegate { Done(dir, error); });
            });
            worker.SetApartmentState(ApartmentState.STA);
            worker.IsBackground = true;
            worker.Start();
        }

        void Done(string dir, string error)
        {
            bar.Style = ProgressBarStyle.Blocks;
            if (error != null)
            {
                go.Enabled = browse.Enabled = folder.Enabled = desktop.Enabled = true;
                MessageBox.Show(this, error, App, MessageBoxButtons.OK, MessageBoxIcon.Error);
                return;
            }
            bar.Value = bar.Maximum;
            if (MessageBox.Show(this, T("Installazione completata. Aprire livetrade-cod adesso?",
                                        "Installation complete. Open livetrade-cod now?"),
                                App, MessageBoxButtons.YesNo, MessageBoxIcon.Information) == DialogResult.Yes)
            {
                try { Launch(dir); } catch (Exception exc) { MessageBox.Show(this, exc.Message, App); }
            }
            Close();
        }
    }
}
