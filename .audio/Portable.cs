using System;
using System.IO;
using System.IO.Compression;
using System.Diagnostics;
using System.Windows.Forms;
using System.Reflection;

class Podcast {
    [STAThread]
    static int Main(string[] args) {
        bool check = args.Length == 1 && args[0] == "--check";
        try {
            Assembly app = Assembly.GetExecutingAssembly();
            string root = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                "PodcastEditor", app.ManifestModule.ModuleVersionId.ToString("N"));
            if (!Directory.Exists(root)) {
                string stage = root + "." + Guid.NewGuid().ToString("N");
                Directory.CreateDirectory(stage);
                using (var zip = ZipFile.OpenRead(app.Location)) {
                    zip.ExtractToDirectory(stage);
                }
                try { Directory.Move(stage,root); }
                catch (IOException) { if (!Directory.Exists(root)) throw; }
            }
            // The light build carries the editor code only. Use either
            // the adjacent project assets or a previously unpacked runtime.
            string assets = root;
            string python = Path.Combine(root,"pythonw.exe");
            if (!File.Exists(python)) {
                string adjacent = Path.Combine(Path.GetDirectoryName(app.Location),".audio");
                string installed = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                    "Programs","Python","Python314","pythonw.exe");
                if (File.Exists(installed) && Directory.Exists(Path.Combine(adjacent,"asr")) &&
                    Directory.Exists(Path.Combine(adjacent,"imageio_ffmpeg"))
#if !VOICE_ONLY
                    &&
                    Directory.Exists(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile),
                    ".cache","huggingface","hub","models--Systran--faster-whisper-small","snapshots"))
#endif
                    ) {
                    python = installed;
                    assets = adjacent;
                } else {
                    foreach (string dir in Directory.GetDirectories(Path.GetDirectoryName(root))) {
                        if (File.Exists(Path.Combine(dir,"pythonw.exe")) &&
#if VOICE_ONLY
                            Directory.Exists(Path.Combine(dir,"imageio_ffmpeg")) &&
#else
                            File.Exists(Path.Combine(dir,"model","model.bin")) &&
#endif
                            Directory.Exists(Path.Combine(dir,"asr"))) {
                            assets = dir;
                            python = Path.Combine(dir,"pythonw.exe");
                            break;
                        }
                    }
                }
                if (!File.Exists(python)) {
                    string[] candidates = {installed,
                        Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles),"Python314","pythonw.exe"),
                        Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"Python","pythoncore-3.14-64","pythonw.exe")};
                    foreach (string candidate in candidates) {
                        if (File.Exists(candidate)) { python=candidate; assets=Directory.Exists(adjacent) ? adjacent : root; break; }
                    }
                }
            }
            if (!File.Exists(python)) {
                if (!check && MessageBox.Show("برای اجرای برنامه، پایتون ۳٫۱۴ نسخهٔ ۶۴ بیتی همراه با Tcl/Tk و pip لازم است. صفحهٔ دریافت باز شود؟",
                    "Podcast Light",MessageBoxButtons.YesNo,MessageBoxIcon.Information,MessageBoxDefaultButton.Button1,
                    MessageBoxOptions.RightAlign | MessageBoxOptions.RtlReading)==DialogResult.Yes)
                    Process.Start("https://www.python.org/downloads/windows/");
                return 101;
            }
            #if VOICE_ONLY
            string script = check ? "check_runtime.py" : "interface.py";
#else
            string script = check ? "check_runtime.py" : "prerequisites.py";
#endif
            var start = new ProcessStartInfo(python,
                "-I -B -X utf8 -c \"import os,sys,runpy;sys.path.insert(0,os.getcwd());runpy.run_path('"+script+"',run_name='__main__')\"");
            start.WorkingDirectory = root;
            start.UseShellExecute = false;
            start.EnvironmentVariables["PODCAST_ASSETS"] = assets;
#if VOICE_ONLY
            start.EnvironmentVariables["PODCAST_VOICE_ONLY"] = "1";
#endif
            string runtime = Path.GetDirectoryName(python);
            start.EnvironmentVariables["TCL_LIBRARY"] = Path.Combine(runtime,"tcl","tcl8.6");
            start.EnvironmentVariables["TK_LIBRARY"] = Path.Combine(runtime,"tcl","tk8.6");
            start.EnvironmentVariables["PATH"] = runtime + ";" + Path.Combine(runtime,"DLLs") + ";" + Environment.SystemDirectory;
            using (var child=Process.Start(start)) {
                child.WaitForExit();
                if (child.ExitCode != 0 && !check)
                    MessageBox.Show("The podcast editor could not start. Please check the available disk space and Windows version.","Podcast");
                return child.ExitCode;
            }
        } catch (Exception e) {
            if (!check) MessageBox.Show(e.Message,"Podcast");
            return 100;
        }
    }
}
