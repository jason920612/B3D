"""獨立桌面程式入口。檔案選擇後才建立工作副本。"""
from pathlib import Path
import tkinter as tk
from tkinter import filedialog
from uuid import uuid4


def choose(args):
    bg, panel, fg, muted, mint = "#10141b","#191f29","#edf3f8","#a6b4c6","#51ddbf"
    root = tk.Tk()
    root.title("B3D  /  Game Studio")
    root.configure(bg=bg)
    root.resizable(False,False)
    font = ("Microsoft JhengHei UI",10)
    root.option_add("*Font",font)
    root.option_add("*highlightColor",mint)
    cover = tk.Canvas(root,width=298,height=424,bg="#162837",highlightthickness=0)
    cover.grid(row=0,column=0,sticky="nsew")
    # 以向量元素繪製樣本封面，文字仍由原生控制項渲染。
    for i,color in enumerate(("#1a3545","#254656","#355765","#536b73")):
        cover.create_rectangle(0,126+i*29,298,300,fill=color,outline="")
    cover.create_oval(174,112,242,180,fill="#ffbf78",outline="")
    cover.create_polygon(0,264,45,229,88,253,151,235,210,258,298,213,298,292,0,292,fill="#243c47")
    cover.create_rectangle(0,263,298,425,fill="#102e3c",outline="")
    for x,y,w in [(180,276,61),(192,282,33),(232,292,11),(10,279,39),(22,289,30),(241,319,32)]:
        cover.create_line(x,y,x+w,y,fill="#49747a",width=2)
    cover.create_polygon(0,314,83,261,127,258,177,281,226,293,243,325,0,345,fill="#0d1c28")
    cover.create_polygon(60,271,103,258,132,258,173,278,117,269,fill="#57ae99")
    cover.create_polygon(88,263,101,162,129,162,139,263,fill="#f4e4cc")
    cover.create_polygon(96,198,133,198,135,218,94,218,fill="#cc5847")
    cover.create_polygon(116,162,129,162,139,263,118,263,fill="#1a2631",stipple="gray25")
    cover.create_rectangle(106,238,119,263,fill="#172531",outline="")
    cover.create_polygon(115,147,0,120,0,169,fill="#e8d9a5",stipple="gray25")
    cover.create_rectangle(91,161,138,167,fill="#0e1e2b",outline="")
    cover.create_rectangle(101,139,128,160,fill="#f9d27e",outline="#0e1e2b",width=3)
    cover.create_polygon(95,139,114,121,134,139,fill="#d96d53")
    cover.create_text(24,30,text="B3D",anchor="nw",fill=mint,font=("Segoe UI",19,"bold"))
    cover.create_text(25,68,text="G A M E    S T U D I O",anchor="nw",fill=fg,font=("Segoe UI",9))
    cover.create_text(24,353,text="海岬燈塔",anchor="nw",fill=fg,font=("Microsoft JhengHei UI",17,"bold"))
    cover.create_text(25,389,text="LIGHTHOUSE   /   glTF   /   23 個節點",anchor="nw",fill=muted)
    body = tk.Frame(root,bg=bg,padx=28,pady=26)
    body.grid(row=0,column=1,sticky="nsew")
    path = tk.StringVar()
    worlds = tk.StringVar(value=", ".join(args.world or ["coast"]))
    error = tk.StringVar()
    selected = []

    def label(text):
        tk.Label(body,text=text,fg=muted,bg=bg).pack(anchor="w",pady=(9,3))

    def entry(parent,var):
        return tk.Entry(parent,textvariable=var,width=27,bg=panel,fg=fg,insertbackground=mint,
                        relief="flat",highlightbackground="#344050",highlightthickness=1)

    def button(parent,text,fn,primary=False):
        b = tk.Button(parent,text=text,command=fn,relief="flat",bg=mint if primary else "#273444",
                      fg=bg if primary else fg,activebackground="#89f5de",activeforeground=bg,
                      cursor="hand2",padx=10,pady=6,highlightbackground=bg,highlightthickness=2)
        b.bind("<Return>",lambda _:fn())
        return b

    def browse():
        dest = filedialog.askdirectory(parent=root,title="選擇 B3D 工作空間")
        if dest:
            path.set(dest)

    def existing():
        target = Path(path.get()).expanduser()
        names = list(dict.fromkeys(w.strip() for w in worlds.get().split(",") if w.strip()))
        if not path.get() or not (target/".b3d").is_dir():
            return error.set("請選擇已初始化的工作空間")
        if not names:
            return error.set("請填寫至少一個世界 ID")
        args.world = names
        args.workspace = target
        selected.append(True)
        root.destroy()

    def sample(example):
        dest = filedialog.askdirectory(parent=root,title="選擇新工作空間的存放位置")
        if dest:
            args.example=example
            args.workspace = Path(dest)/(example+"-"+uuid4().hex[:8])
            args.command = "sample"
            selected.append(True)
            root.destroy()

    tk.Label(body,text="開啟工作空間",fg=fg,bg=bg,
             font=("Microsoft JhengHei UI",16,"bold")).pack(anchor="w",pady=(0,5))
    label("專案資料夾")
    row = tk.Frame(body,bg=bg)
    row.pack(fill="x")
    entry(row,path).pack(side="left",fill="both",expand=True,padx=(0,5))
    browse_button = button(row,"瀏覽",browse)
    browse_button.pack(side="right")
    label("世界 ID   ·   多個世界用逗號分隔")
    entry(body,worlds).pack(fill="x",ipady=6)
    tk.Label(body,textvariable=error,fg="#ffc86d",bg=bg).pack(anchor="w",pady=2)
    button(body,"開啟專案    →",existing,True).pack(fill="x")
    tk.Frame(body,bg="#344050",height=1).pack(fill="x",pady=17)
    tk.Label(body,text="建立範例工作空間",bg=bg,fg=muted).pack(anchor="w",pady=(0,7))
    samples = tk.Frame(body,bg=bg)
    samples.pack(fill="x")
    button(samples,"海岬燈塔",lambda:sample("lighthouse")).pack(side="left",fill="x",expand=True,padx=(0,4))
    button(samples,"港口路燈",lambda:sample("street_lamp")).pack(side="left",fill="x",expand=True)
    root.bind("<Escape>",lambda _:root.destroy())
    browse_button.focus_set()
    root.mainloop()
    return bool(selected)
