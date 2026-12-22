#target illustrator
/* DK6 · 工厂套版。只打开经核准的本地文件，先看《母版设置》。 */
(function () {
    var MM = 72 / 25.4, EPS = 0.05 * MM, faces = ["F1", "S1", "F2", "S2"];
    var core = "version customer key template width_mm height_mm";
    var front = "addr1 addr2 front_item origin";
    var side = "side_item desc pack gw nw measurement ctns";
    var tj = "sender po dept to1 to2 to3 to4 style pack ready ticket cartons country";
    var zu = "line1 line2 line3 line4 line5 line6 line7";
    function check(ok, why) { if (!ok) throw new Error(why); }
    function same(a, b) { return Math.abs(a - b) <= EPS; }
    function safe(s) {
        return /^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$/.test(s) && !/\.$/.test(s) &&
          !/^(con|nul|aux|prn|com[1-9]|lpt[1-9])(\.|$)/i.test(s);
    }
    function number(s) { return /^\d+(\.\d+)?$/.test(s) && isFinite(+s) && (+s) > 0; }
    function verifyGTIN(s) {
        if (!/^\d{14}$/.test(s) || /^0+$/.test(s)) return false;
        var n = 0;
        for (var i = 0; i < 14; i++) n += (+s.charAt(i)) * (i % 2 ? 1 : 3);
        return n % 10 === 0;
    }
    function fields(c, f) {
        if (c === "FORMATA") return f.charAt(0) === "F" ? front : side;
        if (c === "FORMATC") return zu;
        if (c === "FORMATB") return f.charAt(1) === "1" ? tj : "";
        throw new Error("未知客户。");
    }
    function parse(raw) {
        var lines = raw.replace(/\r\n/g,"\n").replace(/\n$/,"").split("\n");
        var h = lines.shift().split("\t"), rows = [], seen = {}, c, i, k;
        check(h.slice(0,6).join(" ") === core && lines.length, "请使用完整 DK6 制表符文件。");
        for (i = 0; i < lines.length; i++) {
            var v = lines[i].split("\t"), row = {}, err = "第 " + (i+2) + " 行，";
            if (!i) {
                c = v[1];
                var names = (core+" "+(c==="FORMATA" ? "barcode_file gtin "+front+" "+side :
                    c==="FORMATB" ? tj : c==="FORMATC" ? zu : "")).split(" ");
                check(names.length > 6 && h.slice().sort().join("\t") === names.sort().join("\t"),
                    "客户或变量列不符。请用原始套版表，不要编辑列名。");
            }
            check(v.length === h.length && v[0] === "DK6" && v[1] === c, err+"列数、客户或版本不符。");
            for (k = 0; k < h.length; k++) {
                var s = v[k];
                check(/^[\x20-\x7e]+$/.test(s) && /\S/.test(s) && !/[{}]/.test(s) &&
                    !/^\s*(TBD|N\/A|NULL|NONE|UNKNOWN|\?+)\s*$/i.test(s), err+"空值或异常字符 "+h[k]);
                if (h[k] === "desc") {
                    s = s.replace(/\\n/,"\r");
                    check(!/\r/.test(s) || /^.*\S\r\S.*$/.test(s), err+"品名分行不完整。");
                }
                check(!/\\/.test(s), err+"仅 desc 可用一次字面 \\n。");
                row[h[k]] = s;
            }
            var id = "$"+row.key.toLowerCase();
            check(safe(row.key) && !seen[id], err+"版号冲突或不安全。");
            seen[id] = true;
            check(/\.ai$/i.test(row.template) && safe(row.template.slice(0,-3)), err+"母版名不符。");
            check(number(row.width_mm) && number(row.height_mm), err+"缺实尺。");
            if (c === "FORMATA") {
                check(verifyGTIN(row.gtin) && row.barcode_file === row.gtin+".pdf", err+"GTIN 或条码文件名不符。");
            }
            rows.push(row);
        }
        return rows;
    }
    function inside(b, a, label) {
        check(b && a && b[2]>b[0] && b[1]>b[3] && b[0]>=a[0]-EPS && b[1]<=a[1]+EPS &&
            b[2]<=a[2]+EPS && b[3]>=a[3]-EPS, label+" 越界或为空。");
    }
    function separate(items) {
        for (var i=0; i<items.length; i++) for (var k=0; k<i; k++) {
            var a=items[i].b, b=items[k].b;
            check(Math.min(a[2],b[2])-Math.max(a[0],b[0])<=EPS ||
                Math.min(a[1],b[1])-Math.max(a[3],b[3])<=EPS, items[i].n+" 与 "+items[k].n+" 占区重叠。");
        }
    }
    function clean(p) {
        check(!p.hidden && !p.locked && p.opacity === 100 && p.blendingMode === BlendModes.NORMAL,
            p.name+" 含隐藏、锁定、透明或混合效果。");
    }
    function black(c) {
        check(c && c.typename==="CMYKColor" && c.black===100 && c.cyan===0 &&
            c.magenta===0 && c.yellow===0,"请检查印刷色，只收纯 K100。");
    }
    function rectangle(p) {
        check(p.typename==="PathItem" && p.closed && p.pathPoints.length===4 && !p.guides,
            p.name+" 需要普通矩形。");
        var a=p.pathPoints, b=p.geometricBounds;
        for (var i=0;i<4;i++) {
            var u=a[i], v=a[(i+1)%4].anchor, x=u.anchor[0], y=u.anchor[1];
            check(same(x,u.leftDirection[0]) && same(y,u.leftDirection[1]) &&
                same(x,u.rightDirection[0]) && same(y,u.rightDirection[1]) &&
                same(x,v[0])!==same(y,v[1]), p.name+" 必须用水平、垂直直线。");
        }
        check(same(Math.abs(p.area)/(b[2]-b[0]), b[1]-b[3]), p.name+" 不是矩形。");
        return b;
    }
    function vector(p, slot, isCode) {
        clean(p);
        inside(p.geometricBounds,slot,p.name);
        var q, i, n=0;
        if (p.typename==="PathItem") {
            check(p.closed && !p.guides && !p.stroked, "须用闭合实底轮廓。");
            if (p.clipping) {
                check(isCode && !p.filled, "仅码图允许整页无色裁切蒙版。");
                inside(slot,rectangle(p),"码图裁切范围");
                return 0;
            }
            check(p.filled && !p.fillOverprint,"发现空路径或叠印。");
            black(p.fillColor);
            return 1;
        }
        if (p.typename==="CompoundPathItem") q=p.pathItems;
        else if (p.typename==="GroupItem") {
            check(isCode || !p.clipped,"母版不得使用剪切蒙版。");
            q=p.pageItems;
        } else throw new Error("发现非轮廓对象 "+p.typename+"。");
        for (i=0;i<q.length;i++) n+=vector(q[i],slot,isCode);
        check(n>0,"发现空组。");
        return n;
    }
    function input(dir, name) {
        var f=new File(dir.fullName+"/"+name);
        check(f.exists && !f.alias && f.length>0 && f.parent.fullName === dir.fullName,
            "缺少受控文件或路径不符 "+name);
        return f;
    }
    function index(layer, textMode) {
        var map={}, items=layer.pageItems;
        for (var i=0;i<items.length;i++) {
            var p=items[i], n=p.name, a=n.split("|");
            clean(p);
            if (textMode) {
                check(p.typename==="TextFrame" && p.kind===TextType.POINTTEXT && a.length===4 &&
                    a[0]==="DK" && a[3] && p.contents==="X", "点文字或命名不合规则 "+n);
                n=a[1]+"|"+a[2];
            }
            check(n && !map["$"+n],"空名称或重名 "+n);
            map["$"+n]=p;
        }
        return map;
    }
    function take(map,name) {
        var p=map["$"+name];
        check(p,"母版缺 "+name);
        delete map["$"+name];
        return p;
    }
    function exhausted(map) {
        for (var n in map) if (n.charAt(0)==="$") throw new Error("多余对象 "+n.substring(1));
    }
    function box(map,n) {
        var p=take(map,n);
        check(!p.clipping && !p.filled, n+" 需无填色。");
        return rectangle(p);
    }
    function expectDoc(doc,r) {
        check(doc.documentColorSpace===DocumentColorSpace.CMYK && doc.artboards.length===1 &&
            (!doc.scaleFactor || doc.scaleFactor===1),"仅支持普通画布、CMYK、单画板。");
        check(!doc.placedItems.length && !doc.rasterItems.length && !doc.variables.length && !doc.dataSets.length,
            "不收链接、位图、变量库或历史数据集。");
        var b=doc.artboards[0].artboardRect;
        check(same(b[2]-b[0],MM*r.width_mm) && same(b[1]-b[3],MM*r.height_mm),"母版画板实尺与本单不符。");
        return b;
    }
    function plan(doc,r) {
        var board=expectDoc(doc,r), c=r.customer, arr=[], zones=[], codes=[];
        check(doc.layers.length===3,"母版只留三个指定图层。");
        var layers={};
        for (var i=0;i<3;i++) {
            var l=doc.layers[i];
            check(l.visible && !l.locked && !l.layers.length && l.opacity===100 &&
                l.blendingMode===BlendModes.NORMAL && l.printable===(l.name!=="LIMITS"),
                "图层 "+l.name+" 的可见性、打印、锁定、嵌套或混合异常。");
            layers["$"+l.name]=l;
        }
        var a=layers["$ART|"+c+"|"+r.template.slice(0,-3)], t=layers.$TYPE, g=layers.$LIMITS;
        check(a && t && g, "客户、母版编号或图层名称不匹配。");
        var fixed=index(a,false), writes=index(t,true), limits=index(g,false);
        for (i=0;i<faces.length;i++) {
            var f=faces[i], live=box(limits,"LIVE|"+f), use=[], j, b, n, p;
            inside(live,board,f); zones.push({n:f,b:live});
            var names=["GROUPX"];
            if (c==="FORMATA" && f.charAt(0)==="F") {
                names.push("FORMATA","C","E");
                n="BAR|"+f; b=box(limits,n); inside(b,live,n);
                codes.push({n:n,b:b}); use.push({n:n,b:b});
            }
            if (c==="FORMATB" && f.charAt(1)==="1") names.push("TABLE");
            for (j=0;j<names.length;j++) {
                n=names[j]+"|"+f; p=take(fixed,n); b=p.geometricBounds;
                vector(p,live,false);
                if (names[j]==="C" || names[j]==="E") check(b[1]-b[3]>=50*MM,n+" 墨高不足 50 mm。");
                use.push({n:n,b:b});
            }
            var vars=fields(c,f);
            if (vars) {
                var list=vars.split(" ");
                for (j=0;j<list.length;j++) {
                    n=list[j]+"|"+f; p=take(writes,n); b=box(limits,"BOX|"+n);
                    inside(b,live,n);
                    use.push({n:n,b:b});
                    arr.push({n:n,b:b,font:p.name.split("|")[3],p:p,value:r[list[j]]});
                }
            }
            separate(use);
        }
        separate(zones);
        exhausted(fixed); exhausted(writes); exhausted(limits);
        check(doc.textFrames.length===arr.length,"有额外文字。");
        g.remove();
        return {writes:arr,codes:codes};
    }
    function typeCheck(v) {
        var p=v.p, attr=p.textRange.characterAttributes;
        check(p.contents===v.value && p.lines.length===v.value.split("\r").length,
            v.n+" 行数或内容不符。");
        check(app.textFonts.getByName(v.font).name===v.font && attr.textFont.name===v.font,
            "字体缺失、混用或替代 "+v.font);
        black(attr.fillColor);
        check(attr.strokeColor.typename==="NoColor" && !attr.overprintFill,
            v.n+" 有描边或叠印。");
    }
    function placeCode(doc,file,slot) {
        var b=slot.b, layer=doc.layers.add();
        layer.name=slot.n;
        doc.activeLayer=layer;
        var p=doc.placedItems.add();
        p.file=file;
        check(same(p.width,b[2]-b[0]) && same(p.height,b[1]-b[3]),
            slot.n+" 实尺不符。核对核准 PDF、页面边界及放置选项，禁止缩放。");
        p.position=[b[0],b[1]];
        inside(p.geometricBounds,b,slot.n);
        p.embed();
        app.redraw();
        check(!doc.placedItems.length && !doc.rasterItems.length && layer.printable && layer.visible,
            "码图有位图、未嵌入或不可印。");
        var n=0;
        for (var i=0;i<layer.pageItems.length;i++) n+=vector(layer.pageItems[i],b,true);
        check(n>=39,slot.n+" 码图轮廓数异常。");
    }
    function save(doc,dir,name) {
        var f=new File(dir.fullName+"/"+name+".ai");
        check(!f.exists && !(new Folder(f.fullName)).exists,"目标已存在。");
        var opt=new IllustratorSaveOptions();
        opt.pdfCompatible=true; opt.compressed=true;
        doc.saveAs(f,opt);
        app.redraw();
        check(f.exists && f.length>0 && doc.fullName.fullName===f.fullName,"保存失败 "+name);
        return f;
    }
    function openNew(file) {
        var n=app.documents.length, d=app.open(file);
        check(app.documents.length===n+1, "文档已打开或未能独立打开。");
        return d;
    }
    function build(r,dir) {
        var doc=null, i;
        try {
            doc=openNew(r.master);
            var p=plan(doc,r), a=p.writes;
            for (i=0;i<a.length;i++) a[i].p.contents=a[i].value;
            app.redraw();
            for (i=0;i<a.length;i++) typeCheck(a[i]);
            for (i=0;i<p.codes.length;i++) placeCode(doc,r.code,p.codes[i]);
            check(doc.textFrames.length===a.length,"码图含活动文字。");
            expectDoc(doc,r);
            var ed=save(doc,dir,r.key+"_EDIT");
            doc.close(SaveOptions.DONOTSAVECHANGES); doc=null;
            doc=openNew(ed);
            expectDoc(doc,r);
            check(doc.layers.length===2+p.codes.length && doc.textFrames.length===a.length,"可改副本复读不符。");
            var frames=indexFilled(doc.layers.getByName("TYPE"));
            for (i=0;i<a.length;i++) {
                var v=a[i];
                v.p=take(frames,"DK|"+v.n+"|"+v.font);
                typeCheck(v);
                var outline=v.p.createOutline();
                vector(outline,v.b,false);
                outline.name="OUT|"+v.n;
            }
            exhausted(frames);
            check(!doc.textFrames.length, "仍有文字未转曲。");
            expectDoc(doc,r);
            save(doc,dir,r.key+"_OUTLINE");
        } finally {
            if (doc) doc.close(SaveOptions.DONOTSAVECHANGES);
        }
    }
    function indexFilled(layer) {
        var a={};
        for (var i=0;i<layer.pageItems.length;i++) {
            var p=layer.pageItems[i];
            check(p.typename==="TextFrame" && !a["$"+p.name],"可改文字对象类型或名称异常。");
            a["$"+p.name]=p;
        }
        return a;
    }
    // FIPS 180-4 SHA-256. File.encoding=BINARY is one character per byte.
    function digest(file,keep) {
        var k=[
            0x428a2f98,0x71374491,0xb5c0fbcf,0xe9b5dba5,0x3956c25b,0x59f111f1,0x923f82a4,0xab1c5ed5,
            0xd807aa98,0x12835b01,0x243185be,0x550c7dc3,0x72be5d74,0x80deb1fe,0x9bdc06a7,0xc19bf174,
            0xe49b69c1,0xefbe4786,0x0fc19dc6,0x240ca1cc,0x2de92c6f,0x4a7484aa,0x5cb0a9dc,0x76f988da,
            0x983e5152,0xa831c66d,0xb00327c8,0xbf597fc7,0xc6e00bf3,0xd5a79147,0x06ca6351,0x14292967,
            0x27b70a85,0x2e1b2138,0x4d2c6dfc,0x53380d13,0x650a7354,0x766a0abb,0x81c2c92e,0x92722c85,
            0xa2bfe8a1,0xa81a664b,0xc24b8b70,0xc76c51a3,0xd192e819,0xd6990624,0xf40e3585,0x106aa070,
            0x19a4c116,0x1e376c08,0x2748774c,0x34b0bcb5,0x391c0cb3,0x4ed8aa4a,0x5b9cca4f,0x682e6ff3,
            0x748f82ee,0x78a5636f,0x84c87814,0x8cc70208,0x90befffa,0xa4506ceb,0xbef9a3f7,0xc67178f2
        ];
        var h=[0x6a09e667,0xbb67ae85,0x3c6ef372,0xa54ff53a,0x510e527f,0x9b05688c,0x1f83d9ab,0x5be0cd19],w=[];
        function compress(s,off) {
            var a=h[0],b=h[1],c=h[2],d=h[3],e=h[4],f=h[5],g=h[6],z=h[7],i,x,y,t,u;
            for (i=0;i<16;i++,off+=4)
                w[i]=(s.charCodeAt(off)<<24)|(s.charCodeAt(off+1)<<16)|(s.charCodeAt(off+2)<<8)|s.charCodeAt(off+3);
            for (i=16;i<64;i++) {
                x=w[i-15]; y=w[i-2];
                t=((x>>>7)|(x<<25))^((x>>>18)|(x<<14))^(x>>>3);
                u=((y>>>17)|(y<<15))^((y>>>19)|(y<<13))^(y>>>10);
                w[i]=(w[i-16]+t+w[i-7]+u)|0;
            }
            for (i=0;i<64;i++) {
                x=((e>>>6)|(e<<26))^((e>>>11)|(e<<21))^((e>>>25)|(e<<7));
                y=((a>>>2)|(a<<30))^((a>>>13)|(a<<19))^((a>>>22)|(a<<10));
                t=(z+x+((e&f)^(~e&g))+k[i]+w[i])|0;
                u=(y+((a&b)^(a&c)^(b&c)))|0;
                z=g;g=f;f=e;e=(d+t)|0;d=c;c=b;b=a;a=(t+u)|0;
            }
            h[0]=(h[0]+a)|0;h[1]=(h[1]+b)|0;h[2]=(h[2]+c)|0;h[3]=(h[3]+d)|0;
            h[4]=(h[4]+e)|0;h[5]=(h[5]+f)|0;h[6]=(h[6]+g)|0;h[7]=(h[7]+z)|0;
        }
        var n=file.length, buf="", raw="", off=0, size, part, i, got="";
        check(file.open("r"),"无法读取 "+file.name);
        try {
            file.encoding="BINARY";
            check(file.seek(0,0),"不能从文件开头读取 "+file.name);
            while(off<n) {
                size=Math.min(n-off,65536);
                part=file.read(size);
                check(part.length===size,"文件读取不完整 "+file.name);
                if (keep) raw+=part;
                off+=size;
                for(i=0;i+64<=size;i+=64) compress(part,i);
                // The chunk length is a multiple of 64 except in the last read.
                buf=part.substring(i);
            }
        } finally {file.close();}
        buf+="\x80";
        while(buf.length%64!==56)buf+="\x00";
        for(i=7;i>=0;i--)buf+=String.fromCharCode(Math.floor(n*8/Math.pow(256,i))%256);
        for(i=0;i<buf.length;i+=64)compress(buf,i);
        for(i=0;i<8;i++)got+=("00000000"+(h[i]>>>0).toString(16)).slice(-8);
        return {hex:got,raw:raw};
    }
    function snapshot(f) {
        check(f.exists && !f.alias && f.length>0,"文件缺失或为别名 "+f.name);
        return f.length+"|"+f.modified.getTime();
    }
    function verify(inputFile) {
        check(inputFile.name==="DK6.tsv" && !inputFile.parent.alias && !/^[\\\/]{2}/.test(inputFile.fsName)
            && inputFile.length<=8388608,"只选本地受控的 DK6.tsv。");
        var dir=inputFile.parent, mf=input(dir,"DK6.sha256");
        check(mf.length<=8388608,"摘要清单过大。");
        var refs=[{file:mf,stamp:snapshot(mf)}], lines=digest(mf,true).raw.replace(/\n$/,"").split("\n");
        var catalog={}, required={"$DK6.tsv":true}, seen={}, i, m, n, f, entry, data, raw;
        for(i=0;i<lines.length;i++) {
            m=/^([a-f0-9]{64})  ([A-Za-z0-9._-]+)$/.exec(lines[i]);
            check(m && m[0]===lines[i],"DK6.sha256 格式不正确，第 "+(i+1)+" 行。");
            n=m[2];
            check(n==="DK6.tsv" || (/\.ai$/i.test(n) && safe(n.slice(0,-3))) ||
                /^\d{14}\.pdf$/.test(n),"清单含非套版文件 "+n);
            check(!seen["$"+n.toLowerCase()],"清单重复列出 "+n);
            seen["$"+n.toLowerCase()]=true;
            f=n==="DK6.tsv" ? inputFile : input(dir,n);
            entry={file:f,stamp:snapshot(f),expected:m[1]};
            catalog["$"+n]=entry;
            refs.push(entry);
        }
        check(catalog["$DK6.tsv"],"缺 DK6.tsv 摘要。");
        function stable() {
            for(var j=0;j<refs.length;j++)
                check(snapshot(refs[j].file)===refs[j].stamp,"套版期间原件变动 "+refs[j].file.name);
        }
        for(i=1;i<refs.length;i++) {
            entry=refs[i]; f=entry.file;
            data=digest(f,f===inputFile);
            check(data.hex===entry.expected,"文件与清单不符 "+f.name+"。请从已核准版本整批重新生成。");
            if(f===inputFile)raw=data.raw;
        }
        stable();
        var rows=parse(raw);
        for(i=0;i<rows.length;i++) {
            required["$"+rows[i].template]=true;
            if(rows[i].barcode_file)required["$"+rows[i].barcode_file]=true;
        }
        for(n in required) if(n.charAt(0)==="$") check(catalog[n],"清单漏文件 "+n.substring(1));
        for(n in catalog) if(n.charAt(0)==="$") check(required[n],"清单多文件 "+n.substring(1));
        for(i=0;i<rows.length;i++) {
            rows[i].master=catalog["$"+rows[i].template].file;
            if(rows[i].barcode_file)rows[i].code=catalog["$"+rows[i].barcode_file].file;
        }
        return {rows:rows,stable:stable};
    }
    function available(dir) { return !dir.exists && !(new File(dir.fullName)).exists; }
    function run() {
        var inputFile=File.openDialog("选择已核准的本地 DK6.tsv");
        if (!inputFile) return;
        var base=inputFile.parent, pack=verify(inputFile), rows=pack.rows, i, j, r, prev=app.documents.length;
        for (i=0;i<rows.length;i++) {
            r=rows[i];
            for (j=0;j<prev;j++) {
                var openDoc=app.documents[j], openPath;
                try { openPath=openDoc.fullName.fsName; }
                catch (e) { openPath=""; }
                check(openPath.toLowerCase()!==r.master.fsName.toLowerCase(),"请先手动关闭正在使用的母版。");
            }
        }
        if (!confirm("工厂套版  /  "+rows[0].customer+"  /  "+rows.length+" 版\n"+inputFile.fsName+
            "\n仅当本目录为本地受控副本，套版表、母版和所需码图均已核实且未改动时继续。仅生成待复核副本。")) return;
        var id="DK6_"+(new Date().getTime()), work=new Folder(base.fullName+"/INCOMPLETE_"+id);
        var done=new Folder(base.fullName+"/CHECK_"+id);
        check(available(work) && available(done) && work.create(),"请核实本地写权限或重名目录。");
        try {
            for (i=0;i<rows.length;i++) {
                r=rows[i];
                pack.stable();
                build(r,work);
                check(app.documents.length===prev,"文档状态变化，停止套版。");
            }
            pack.stable();
            check(work.getFiles().length===2*rows.length && available(done) && work.rename(done.name),
                "副本数量异常或无法完成整批归档。");
        } catch (e) {
            throw new Error(r.key+"  "+e.message+"\n整批未完成，勿用 INCOMPLETE 目录内的中间稿。");
        }
        alert("已生成 "+rows.length+" 版可改与转曲副本，待师傅复核。\n"+done.fsName+
            "\n复核实尺、字体、图样、分色、文字、条码及实物。未打印或放行。");
    }
    try { run(); } catch (e) { alert("停止套版\n"+e.message); }
}());
