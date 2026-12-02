// Avvio di livetrade-cod con un'icona propria: apre l'interfaccia senza finestra del terminale.
// Non contiene il programma: lancia il Python dell'ambiente .venv che sta nella stessa cartella.
// Viene compilato sul PC dell'utente da install.bat (compilatore C# incluso in Windows), quindi nel
// repository non c'e' nessun eseguibile.
using System;
using System.Diagnostics;
using System.IO;
using System.Windows.Forms;

static class Avvia
{
    [STAThread]
    static void Main()
    {
        string dir = AppDomain.CurrentDomain.BaseDirectory;
        string python = Path.Combine(dir, ".venv", "Scripts", "pythonw.exe");
        if (!File.Exists(python))
        {
            MessageBox.Show("Prima esegui install.bat in questa cartella.\nRun install.bat in this folder first.",
                            "livetrade-cod", MessageBoxButtons.OK, MessageBoxIcon.Information);
            return;
        }
        ProcessStartInfo start = new ProcessStartInfo(python, "-m livetrade_cod gui");
        start.WorkingDirectory = dir;
        start.UseShellExecute = false;
        Process.Start(start);
    }
}
