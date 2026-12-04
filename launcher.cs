// Запускач "Video Downloader.exe": стартує app.py через pythonw з venv поруч із собою.
// Шляхи відносні до exe, тож папку програми можна переносити.
// Збірка: build_exe.bat
using System;
using System.Diagnostics;
using System.IO;
using System.Windows.Forms;

[assembly: System.Reflection.AssemblyTitle("Video Downloader")]
[assembly: System.Reflection.AssemblyProduct("Video Downloader")]
[assembly: System.Reflection.AssemblyVersion("1.0.0.0")]

static class Launcher
{
    [STAThread]
    static void Main()
    {
        string dir = AppDomain.CurrentDomain.BaseDirectory;
        string pythonw = Path.Combine(dir, @"venv\Scripts\pythonw.exe");
        string app = Path.Combine(dir, "app.py");

        if (!File.Exists(pythonw) || !File.Exists(app))
        {
            MessageBox.Show(
                "Не знайдено середовище Python програми.\n\n" +
                "Запустіть один раз run.bat у папці програми — він усе встановить.\n\n" + dir,
                "Video Downloader", MessageBoxButtons.OK, MessageBoxIcon.Warning);
            return;
        }

        var psi = new ProcessStartInfo(pythonw, "\"" + app + "\" --update-on-exit")
        {
            WorkingDirectory = dir,
            UseShellExecute = false,
        };
        try
        {
            Process.Start(psi);
        }
        catch (Exception e)
        {
            MessageBox.Show("Не вдалося запустити програму:\n\n" + e.Message,
                "Video Downloader", MessageBoxButtons.OK, MessageBoxIcon.Error);
        }
    }
}
