// B3D portable Windows installer. Requires only the inbox .NET Framework.
using System;
using System.IO;
using System.IO.Compression;
using System.Collections.Generic;
using System.Linq;
using System.Reflection;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Web.Script.Serialization;

[assembly: AssemblyTitle("B3D offline installer")]
[assembly: AssemblyVersion("0.5.0.0")]

internal static class Setup {
    public sealed class Item {
        public string path { get; set; }
        public long size { get; set; }
        public string sha256 { get; set; }
    }
    public sealed class Manifest {
        public string product { get; set; }
        public string platform { get; set; }
        public string edition { get; set; }
        public string version { get; set; }
        public int format_version { get; set; }
        public Item[] files { get; set; }
    }

    static readonly JavaScriptSerializer Json = new JavaScriptSerializer { MaxJsonLength = 33554432 };
    static readonly string Home = AppDomain.CurrentDomain.BaseDirectory;
    static readonly UTF8Encoding Utf8 = new UTF8Encoding(false, true);
    static readonly StringComparer IgnoreCase = StringComparer.OrdinalIgnoreCase;
    const string ReleasePattern = @"^[0-9]+\.[0-9]+\.[0-9]+-(core|full)-[0-9a-f]{12}(-[0-9a-f]{8})?\z";
    const string Header = "@rem B3D-MANAGED-V1 ";
    static string Root, Store, Launcher, Package, Selected;
    static string Action = "Install";
    static int Preserved;

    static void Require(bool condition, string error) {
        if (!condition) throw new IOException(error);
    }
    static string Hex(byte[] hash) {
        return BitConverter.ToString(hash).Replace("-", "").ToLowerInvariant();
    }
    static string Sha(byte[] bytes) {
        using (var sha = SHA256.Create()) return Hex(sha.ComputeHash(bytes));
    }
    static string Sha(string file) {
        using (var s = File.OpenRead(file))
        using (var sha = SHA256.Create()) return Hex(sha.ComputeHash(s));
    }
    static bool NoLinks(string path) {
        if (!File.Exists(path) && !Directory.Exists(path)) return true;
        return (File.GetAttributes(path) & FileAttributes.ReparsePoint) == 0;
    }
    static string Resolve(string directory, string relative) {
        Require(!String.IsNullOrEmpty(relative) && !relative.Contains('\\') &&
            !relative.Contains(':') && !Path.IsPathRooted(relative), "Invalid package path " + relative);
        string result = directory;
        foreach (string name in relative.Split('/')) {
            Require(name.Length > 0 && name.TrimEnd(' ', '.') == name &&
                name.IndexOfAny(Path.GetInvalidFileNameChars()) == -1 &&
                !Regex.IsMatch(name, @"^(con|aux|nul|prn|com[0-9]|lpt[0-9])(\.|$)", RegexOptions.IgnoreCase),
                "Invalid package component " + name);
            result = Path.Combine(result, name);
            Require(NoLinks(result), "Refusing linked installation path " + result);
        }
        return result;
    }
    static Manifest Parse(byte[] bytes) {
        Manifest m = Json.Deserialize<Manifest>(Utf8.GetString(bytes).TrimStart('\ufeff'));
        Require(m != null && m.product == "B3D" && m.format_version == 1 && m.platform == "windows-x64"
            && (m.edition == "core" || m.edition == "full") && m.files != null
            && Regex.IsMatch(m.version ?? "", @"^\d+\.\d+\.\d+\z"), "Unsupported B3D manifest");
        var names = new HashSet<string>(IgnoreCase) { "manifest.json" };
        foreach (Item item in m.files) {
            Require(item != null && item.path != null && names.Add(item.path) && item.size >= 0 &&
                Regex.IsMatch(item.sha256 ?? "", "^[0-9a-f]{64}\\z"), "Invalid or duplicate manifest entry");
        }
        Require(names.Contains("b3d.exe") && names.Contains("b3d.cmd"), "Missing B3D entry point");
        return m;
    }
    static string Identifier(Manifest manifest, byte[] bytes) {
        return manifest.version + "-" + manifest.edition + "-" + Sha(bytes).Substring(0, 12);
    }
    static bool Identical(string file, Item item) {
        return File.Exists(file) && new FileInfo(file).Length == item.size && Sha(file) == item.sha256;
    }
    static Manifest Check(string id, bool verify) {
        Require(Regex.IsMatch(id, ReleasePattern), "Invalid version identifier");
        string folder = Resolve(Store, id);
        byte[] data = File.ReadAllBytes(Resolve(folder, "manifest.json"));
        Manifest m = Parse(data);
        string prefix = Identifier(m, data);
        Require(id == prefix || id.StartsWith(prefix + "-", StringComparison.Ordinal), "Modified installation manifest " + id);
        if (verify) foreach (Item item in m.files) {
            Require(Identical(Resolve(folder, item.path), item), "Missing or modified " + item.path);
        }
        return m;
    }

    // The ordered release list and the active launcher are a single atomic file.
    static string Script(List<string> ids) {
        return Header + String.Join(" ", ids) + "\r\n@echo off\r\nsetlocal DisableDelayedExpansion\r\n" +
            "\"%~dp0releases\\" + ids[0] + "\\b3d.exe\" %*\r\nexit /b %errorlevel%\r\n";
    }
    static List<string> State() {
        Require(NoLinks(Launcher) && NoLinks(Store), "Cannot use linked installation files");
        if (!File.Exists(Launcher)) return new List<string>();
        string script = File.ReadAllText(Launcher, Utf8);
        Require(script.StartsWith(Header, StringComparison.Ordinal), "Destination has an unrelated b3d.cmd");
        var ids = script.Split('\r')[0].Substring(Header.Length).Split(' ').ToList();
        Require(ids.All(id => Regex.IsMatch(id, ReleasePattern)) && ids.Distinct().Count() == ids.Count
            && Script(ids) == script, "Installation pointer has been edited");
        return ids;
    }
    static void Save(List<string> ids) {
        if (ids.Count == 0) { File.Delete(Launcher); return; }
        string tmp = Path.Combine(Root, ".switch-" + Guid.NewGuid().ToString("N"));
        try {
            File.WriteAllText(tmp, Script(ids), Encoding.ASCII);
            if (File.Exists(Launcher)) File.Replace(tmp, Launcher, null);
            else File.Move(tmp, Launcher);
        } finally { if (File.Exists(tmp)) File.Delete(tmp); }
    }
    static void Activate(List<string> ids, string id) {
        ids.Remove(id);
        ids.Insert(0, id);
        Save(ids);
    }

    static void EmptyFolder(string path) {
        if (Directory.Exists(path) && NoLinks(path) && !Directory.EnumerateFileSystemEntries(path).Any())
            Directory.Delete(path, false);
    }
    static void Prune(string folder, IEnumerable<string> files) {
        var dirs = new HashSet<string>(IgnoreCase);
        foreach (string file in files) {
            string p = Path.GetDirectoryName(file);
            while (!IgnoreCase.Equals(p, folder) && !String.IsNullOrEmpty(p) && dirs.Add(p))
                p = Path.GetDirectoryName(p);
        }
        foreach (string dir in dirs.OrderByDescending(d => d.Length)) EmptyFolder(dir);
        EmptyFolder(folder);
    }
    static void Install(List<string> ids) {
        string source = Package;
        if (source == null) {
            if (File.Exists(Path.Combine(Home, "manifest.json"))) source = Home;
            else {
                var available = Directory.GetFiles(Home, "B3D-*-windows-x64-*.zip");
                source = available.Where(p => p.EndsWith("-full.zip", StringComparison.OrdinalIgnoreCase))
                    .OrderByDescending(p => p).FirstOrDefault() ?? available.OrderByDescending(p => p).FirstOrDefault();
                Require(source != null, "No package found. Use -Package <zip or extracted folder>.");
            }
        }
        source = Path.GetFullPath(source);
        string manifestName = "manifest.json";
        if (Directory.Exists(source)) {
            byte[] data = File.ReadAllBytes(Resolve(source, manifestName));
            Stage(ids, data, item => File.OpenRead(Resolve(source, item.path)));
            return;
        }
        if (File.Exists(source + ".sha256")) {
            string expected = File.ReadAllText(source + ".sha256").Trim().Split(' ', '\t')[0];
            Require(IgnoreCase.Equals(expected, Sha(source)), "ZIP SHA-256 mismatch");
        }
        using (var zip = ZipFile.OpenRead(source)) {
            var archived = zip.Entries.Where(e => !e.FullName.EndsWith("/")).ToDictionary(e => e.FullName, IgnoreCase);
            Require(archived.ContainsKey(manifestName), "Missing manifest.json");
            var entry = archived[manifestName];
            Require(entry.Length <= Json.MaxJsonLength, "Manifest exceeds size limit");
            byte[] data;
            using (var stream = entry.Open())
            using (var memory = new MemoryStream()) { stream.CopyTo(memory); data = memory.ToArray(); }
            Require(archived.Count == Parse(data).files.Length + 1, "Unexpected ZIP entries");
            Stage(ids, data, item => {
                ZipArchiveEntry e;
                Require(archived.TryGetValue(item.path, out e) && item.size == e.Length, "Missing or truncated " + item.path);
                return e.Open();
            });
        }
    }
    static void Stage(List<string> ids, byte[] data, Func<Item, Stream> read) {
        Manifest m = Parse(data);
        string prefix = Identifier(m, data);
        string existing = ids.FirstOrDefault(id => id == prefix || id.StartsWith(prefix + "-", StringComparison.Ordinal));
        Directory.CreateDirectory(Store);
        // The managed launcher is the only publication point. Build in a new,
        // unpublished release directory: Windows can deny moving an entire tree
        // while even one of its files is being indexed. Never reuse a directory
        // left by an interruption or containing user additions.
        string candidate = prefix;
        string stage = Resolve(Store, candidate);
        while (Directory.Exists(stage) || File.Exists(stage)) {
            candidate = prefix + "-" + Guid.NewGuid().ToString("N").Substring(0, 8);
            stage = Resolve(Store, candidate);
        }
        Directory.CreateDirectory(stage);
        var created = new List<string>();
        bool published = false;
        try {
            foreach (Item item in m.files) {
                string file = Resolve(stage, item.path);
                Directory.CreateDirectory(Path.GetDirectoryName(file));
                using (var output = new FileStream(file, FileMode.CreateNew, FileAccess.Write, FileShare.None)) {
                    created.Add(file);
                    using (var input = read(item)) input.CopyTo(output);
                }
                Require(Identical(file, item), "File validation failed " + item.path);
            }
            string record = Path.Combine(stage, "manifest.json");
            using (var output = new FileStream(record, FileMode.CreateNew, FileAccess.Write, FileShare.None)) {
                created.Add(record);
                output.Write(data, 0, data.Length);
            }
            if (existing != null) Check(existing, true);
            Activate(ids, existing ?? candidate);
            published = existing == null;
        } finally {
            if (!published && Directory.Exists(stage)) {
                foreach (var file in created) File.Delete(file);
                Prune(stage, created);
            }
        }
    }
    static void Remove(List<string> ids) {
        var removing = Selected == null ? ids.ToList() : new List<string> { Selected };
        var plans = new Dictionary<string, List<string>>();
        foreach (string id in removing) {
            Require(ids.Contains(id), "Release not installed " + id);
            string folder = Resolve(Store, id);
            var files = new List<string>();
            foreach (Item item in Check(id, false).files) {
                string file = Resolve(folder, item.path);
                if (!File.Exists(file)) continue;
                if (!Identical(file, item)) { ++Preserved; continue; }
                files.Add(file);
            }
            files.Add(Path.Combine(folder, "manifest.json"));
            plans.Add(folder, files);
        }
        // Windows maps executable images. Detect an in-use release before changing
        // the active pointer or touching a single file from any requested version.
        foreach (var file in plans.Values.SelectMany(group => group)) {
            try {
                using (File.Open(file, FileMode.Open, FileAccess.ReadWrite, FileShare.None)) {}
            } catch (Exception error) {
                throw new IOException("Close B3D and Blender and check file permissions before retrying: " +
                                      file + " (" + error.Message + ")");
            }
        }
        ids.RemoveAll(removing.Contains);
        if (ids.Count != 0) Check(ids[0], true);
        Save(ids);
        foreach (var plan in plans) {
            foreach (var file in plan.Value) File.Delete(file);
            Prune(plan.Key, plan.Value);
            if (Directory.Exists(plan.Key)) ++Preserved;
        }
        EmptyFolder(Store);
    }
    static void Execute() {
        List<string> ids = State();
        switch (Action.ToLowerInvariant()) {
            case "install": Install(ids); break;
            case "verify": Require(ids.Count > 0, "No active release"); Check(ids[0], true); break;
            case "list": break;
            case "rollback":
                Require(ids.Count > 1, "No previous release");
                Check(ids[1], true); Activate(ids, ids[1]); break;
            case "switch":
                Require(ids.Contains(Selected), "Specify an installed -Release");
                Check(Selected, true); Activate(ids, Selected); break;
            case "remove": Require(ids.Count > 0, "No managed installation found"); Remove(ids); break;
            default: throw new IOException("Unknown action " + Action);
        }
        string active = ids.FirstOrDefault();
        Console.WriteLine(Json.Serialize(new { success = true, action = Action, destination = Root, active,
            releases = ids, executable = active == null ? null : Path.Combine(Store, active, "b3d.exe"),
            launcher = active == null ? null : Launcher, preserved = Preserved }));
    }
    static int Main(string[] args) {
        Console.OutputEncoding = Utf8;
        int code = 0;
        try {
            Root = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "B3D");
            for (int i = 0; i < args.Length; i += 2) {
                string key = args[i].TrimStart('-', '/').ToLowerInvariant();
                if (key == "help" || key == "?") {
                    Console.WriteLine("setup.exe [-Action Install|List|Verify|Rollback|Switch|Remove] [-Package zip_or_folder] [-Destination folder] [-Release id]");
                    return 0;
                }
                Require(i + 1 < args.Length && !String.IsNullOrWhiteSpace(args[i+1]), "Missing value " + key);
                switch (key) {
                    case "destination": Root = args[i+1]; break;
                    case "package": Package = args[i+1]; break;
                    case "action": Action = args[i+1]; break;
                    case "release": Selected = args[i+1]; break;
                    default: throw new IOException("Unknown argument " + key);
                }
            }
            Root = Path.GetFullPath(Root).TrimEnd('\\', '/');
            Require(Root.Length > 3 && NoLinks(Root), "Use a dedicated installation folder");
            Store = Path.Combine(Root, "releases");
            Launcher = Path.Combine(Root, "b3d.cmd");
            using (var gate = new Mutex(false, @"Local\B3D-install-" + Sha(Utf8.GetBytes(Root.ToUpperInvariant())))) {
                try { Require(gate.WaitOne(0), "Another setup is active"); } catch (AbandonedMutexException) {}
                try { Execute(); } finally { gate.ReleaseMutex(); }
            }
        } catch (Exception error) {
            Console.WriteLine(Json.Serialize(new { success = false, action = Action, error = error.Message }));
            code = 1;
        }
        if (args.Length == 0 && !Console.IsInputRedirected && !Console.IsOutputRedirected) {
            Console.WriteLine("Press Enter to close.");
            Console.ReadLine();
        }
        return code;
    }
}
