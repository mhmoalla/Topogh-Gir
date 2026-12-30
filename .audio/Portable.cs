using System;
using System.IO;
using System.IO.Compression;
using System.Diagnostics;
using System.Windows.Forms;
using System.Reflection;

[assembly: AssemblyVersion("11.1.0.0")]
[assembly: AssemblyTitle("Podcast TinyASR")]
class Podcast {
    static bool HasTools(string folder) {
        if (!Directory.Exists(Path.Combine(folder,"asr","numpy")) ||
            !Directory.Exists(Path.Combine(folder,"asr","av")) ||
            !Directory.Exists(Path.Combine(folder,"imageio_ffmpeg","binaries"))) return false;
#if VOICE_ONLY
        return true;
#else
        string model = Path.Combine(folder,"model");
        string engine = Path.Combine(folder,"tinyasr.dll");
        if (!File.Exists(Path.Combine(folder,"pythonw.exe"))) {
            if (!Directory.Exists(model)) model = Path.Combine(Path.GetDirectoryName(folder),".android-build");
            if (!File.Exists(engine)) engine = Path.Combine(folder,"tiny-build","tinyasr.dll");
        }
        return File.Exists(engine) && File.Exists(Path.Combine(model,"fa.tzf.gz")) &&
               File.Exists(Path.Combine(model,"silero_vad.onnx.gz"));
#endif
    }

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
            #if !STANDALONE
            // The light build carries the editor code only. Use either
            // the adjacent project assets or a previously unpacked runtime.
            string assets = null;
            string python = null;
            foreach (string dir in Directory.GetDirectories(Path.GetDirectoryName(root))) {
                Guid id;
                if (!Guid.TryParseExact(Path.GetFileName(dir),"N",out id)) continue;
                if (File.Exists(Path.Combine(dir,"pythonw.exe")) && HasTools(dir)) {
                    assets = dir;
                    python = Path.Combine(dir,"pythonw.exe");
                    break;
                }
            }
            if (python == null) {
                string adjacent = Path.Combine(Path.GetDirectoryName(app.Location),".audio");
                string installed = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                    "Programs","Python","Python314","pythonw.exe");
                if (HasTools(adjacent)) {
                    string[] candidates = {installed,
                        Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles),"Python314","pythonw.exe"),
                        Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"Python","pythoncore-3.14-64","pythonw.exe")};
                    foreach (string candidate in candidates) {
                        if (File.Exists(candidate)) { python=candidate; assets=adjacent; break; }
                    }
                }
            }
            if (python == null) {
                if (!check) MessageBox.Show("این نسخهٔ سبک به ابزارهای قبلی نیاز دارد. یک بار نسخهٔ کامل ۱۱٫۰ را روی همین حساب ویندوز اجرا کنید و سپس نسخهٔ سبک را باز کنید.",
                    "Podcast Light",MessageBoxButtons.OK,MessageBoxIcon.Information,MessageBoxDefaultButton.Button1,
                    MessageBoxOptions.RightAlign | MessageBoxOptions.RtlReading);
                return 101;
            }
            #else
            string assets = root;
            string python = Path.Combine(root,"pythonw.exe");
            #endif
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
            start.EnvironmentVariables.Remove("PODCAST_VOICE_ONLY");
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
