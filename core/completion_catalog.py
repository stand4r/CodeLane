"""Offline symbols and member lists for the languages registered by Kvelyra.

Keys are LanguageConfig.name.lower(). Only callables that use parentheses
are marked as functions or methods.
"""
from functools import lru_cache

from extensions.api import CompletionItem

FAMILY = {"ts": "javascript", "tsx": "javascript", "jsx": "javascript", "mm": "cpp", "m": "c"}

FUNCTIONS = {
    "javascript": "fetch parseInt parseFloat isNaN isFinite setTimeout clearTimeout setInterval clearInterval requestAnimationFrame require encodeURIComponent decodeURIComponent alert confirm prompt structuredClone",
    "java": "equals hashCode toString getClass notify notifyAll wait",
    "c": "main printf fprintf snprintf sprintf scanf sscanf puts putchar getchar fgets fopen fclose fread fwrite perror malloc calloc realloc free exit atoi strtol strlen strcmp strncmp strcpy strncpy strcat strstr strchr memcpy memset memmove qsort sizeof",
    "cpp": "main printf scanf malloc free strlen strcmp memcpy memset move forward make_unique make_shared",
    "csharp": "Main ToString Equals GetHashCode GetType nameof typeof sizeof",
    "php": "strlen strpos substr str_replace count array_map array_filter array_merge in_array array_keys explode implode isset empty json_encode json_decode htmlspecialchars trim preg_match print_r var_dump file_get_contents",
    "rb": "puts print p gets require_relative attr_accessor attr_reader attr_writer lambda raise rand",
    "go": "main init len cap make new append copy delete close panic recover print println complex real imag clear min max",
    "rs": "main println! print! eprintln! format! write! assert! assert_eq! dbg! panic! todo! Some Ok Err drop",
    "kt": "main print println readLine readln listOf mutableListOf mapOf mutableMapOf setOf arrayOf require check error run with repeat",
    "swift": "print debugPrint readLine assert precondition fatalError min max abs zip stride",
    "scala": "main println print require assert Some List Seq Map Set Vector Option",
    "dart": "main print assert runApp setState debugPrint identical",
    "ex": "inspect is_atom is_binary is_integer is_list is_map length hd tl elem map_size byte_size send spawn self",
    "erl": "length hd tl element is_list is_atom is_integer is_map map_size spawn self tuple_size list_to_binary binary_to_list",
    "jl": "print println display show typeof eltype size length collect zeros ones rand range push! pop! sort! map filter sum mean include open read write",
    "zig": "main @import @as @intCast @floatCast @sizeOf @typeInfo @TypeOf @ptrCast @memcpy @memset @compileError",
    "v": "$display $monitor $write $finish $stop $clog2 $readmemh $readmemb $signed $unsigned",
    "sol": "require assert revert keccak256 sha256 ripemd160 ecrecover addmod mulmod address payable selfdestruct",
    "m": "NSLog NSMakeRange NSStringFromClass NSClassFromString",
    "mm": "NSLog NSMakeRange NSStringFromClass NSClassFromString",
    "r": "print cat c list data.frame matrix factor library require source read.csv write.csv length names dim nrow ncol summary str head tail mean median sd sum plot lapply sapply subset merge paste seq rep",
    "lua": "print pairs ipairs next type tostring tonumber assert error pcall xpcall select require dofile load setmetatable getmetatable rawget rawset collectgarbage",
    "nim": "echo len high low inc dec add newSeq newString repr typeOf ord chr open readFile writeFile quit",
    "sql": "COUNT SUM AVG MIN MAX COALESCE NULLIF LOWER UPPER LENGTH TRIM SUBSTRING ROUND CAST ABS CONCAT ROW_NUMBER RANK DENSE_RANK",
}

SYMBOLS = {
    "javascript": "Array Boolean Date Error Function JSON Map Math Number Object Promise RegExp Set String Symbol WeakMap WeakSet URL URLSearchParams FormData Event console document window navigator localStorage sessionStorage globalThis undefined NaN Infinity true false null",
    "ts": "any unknown never void number string boolean bigint symbol object readonly keyof infer extends implements declare namespace enum abstract satisfies as is typeof Partial Required Readonly Record Pick Omit ReturnType Parameters Exclude Extract NonNullable",
    "jsx": "React Fragment useState useEffect useMemo useRef useCallback useContext useReducer",
    "java": "String StringBuilder System Object Math Integer Long Double Boolean List ArrayList LinkedList Map HashMap Set HashSet Arrays Collections Optional Stream LocalDate IOException Exception RuntimeException Scanner StringBuffer Thread Runnable Override final extends implements this super instanceof abstract synchronized throws true false null",
    "cpp": "std string vector array map unordered_map unordered_set set pair tuple size_t unique_ptr shared_ptr nullptr constexpr noexcept override virtual inline explicit protected friend operator this bool true false switch case try catch throw",
    "c": "size_t FILE NULL EOF stdin stdout stderr bool true false uint8_t uint16_t uint32_t uint64_t int32_t int64_t extern union volatile inline switch case break continue do default restrict",
    "csharp": "Console System String Math Array DateTime DateTimeOffset TimeSpan Guid List Dictionary HashSet Task Enumerable File Directory Path Environment Exception ArgumentException InvalidOperationException CancellationToken IDisposable IEnumerable IQueryable StringBuilder async await record required init nameof",
    "php": "DateTime DateTimeImmutable Exception RuntimeException PDO Throwable Closure self parent array string bool int float null true false echo include require_once $this $_GET $_POST $_SERVER $_SESSION $_REQUEST $_FILES",
    "rb": "String Array Hash Integer Float Symbol File Dir Time Math Enumerable JSON StandardError nil true false self super rescue ensure yield begin raise puts require attr_accessor",
    "go": "fmt strings strconv errors os io time context http json sync bytes sort log math string int int64 float64 uint byte rune bool error nil true false iota interface type range fallthrough break continue goto",
    "rs": "String Vec Option Result Box Rc Arc HashMap HashSet BTreeMap Iterator Into From Debug Display Default str usize isize u8 u16 u32 u64 i32 i64 f32 f64 bool char true false None Self super async await move unsafe where derive ref dyn type enum",
    "kt": "String StringBuilder Int Long Double Boolean Unit Any Nothing List MutableList Map Set Pair Array IntArray Kotlin object companion override abstract sealed data suspend inline is as in by null true false this super",
    "swift": "String Int UInt Double Float Bool Array Dictionary Set Optional Result Foundation URL Data Date JSONDecoder JSONEncoder DispatchQueue nil true false guard protocol extension override static async await throws try catch self some",
    "scala": "String Int Long Double Boolean Unit Any AnyRef Nothing Option Either Future Try Nil None object sealed implicit class lazy extends override with yield new this super true false",
    "dart": "String int double num bool List Set Map Future Stream Duration DateTime Uri Object dynamic Widget BuildContext StatelessWidget StatefulWidget MaterialApp Scaffold Text Container Column Row async await extends implements required override null true false",
    "sh": "echo printf read test source set unset alias declare typeset readonly getopts eval exec shift trap exit break continue mkdir touch find grep sed awk sort uniq head tail cut tr cat ls cd pwd basename dirname date sleep wait command true false HOME USER PWD PATH SHELL TMPDIR",
    "dockerfile": "FROM RUN CMD LABEL EXPOSE ENV ADD COPY ENTRYPOINT VOLUME USER WORKDIR ARG ONBUILD STOPSIGNAL HEALTHCHECK SHELL AS",
    "ex": "IO Enum List Map String Kernel File Path Task Agent GenServer Process Tuple Keyword Stream DateTime Logger true false nil when with for else end defstruct defmacro require rescue raise",
    "erl": "io lists maps string binary file timer gen_server erlang true false ok error when try catch after of end begin record define include behaviour spec type",
    "hs": "Int Integer Double Bool Char String Maybe Just Nothing Either Left Right IO True False putStrLn putStr print getLine read show map filter foldl foldr length head tail zip sum product reverse take drop otherwise deriving newtype qualified as",
    "jl": "Int Int64 Float64 Bool String Vector Matrix Array Dict Set Tuple Nothing nothing true false Base Main LinearAlgebra Statistics mutable abstract type const local global export try catch finally",
    "zig": "std usize isize u8 u16 u32 u64 i32 i64 f32 f64 bool void true false undefined null error try catch defer errdefer comptime inline test allocator",
    "v": "endmodule $time parameter localparam integer real time initial posedge negedge generate endgenerate genvar default endcase function endfunction task endtask logic always_comb always_ff typedef import interface",
    "sol": "address uint uint256 int256 bytes bytes32 string bool msg block tx abi payable storage memory calldata external public private internal pure view returns constructor override virtual immutable constant indexed true false",
    "asm": "section global extern bits db dw dd dq resb resw resd equ nop syscall int test inc dec mul imul div idiv shl shr sar not neg cmp jne jz jnz jg jl jge jle rax rbx rcx rdx rsi rdi rsp rbp rip eax ebx ecx edx esi edi esp ebp ax bx cx dx al bl cl dl r8 r9 r10 r11 r12 r13 r14 r15",
    "m": "NSObject NSString NSMutableString NSArray NSMutableArray NSDictionary NSMutableDictionary NSNumber NSData NSError NSDate NSURL UIView UIViewController BOOL NSInteger NSUInteger YES NO nil self super id @interface @implementation @property @protocol @end @class @selector @autoreleasepool @import",
    "fs": "List Array Seq Map Set Option Result Async String System Console Some None Ok Error true false printf printfn sprintf failwith id ignore int float string bool async yield return rec mutable interface abstract override",
    "r": "TRUE FALSE NULL NA NaN Inf NA_integer_ NA_character_ data.frame ggplot2 dplyr stats utils base",
    "lua": "string table math io os coroutine package debug utf8 self elseif goto break",
    "pl": "my our state sub foreach elsif unless while until package bless shift unshift pop push splice keys values each map grep sort reverse length scalar split join chomp chop print printf say open close die warn defined exists undef return strict warnings",
    "ml": "List Array Seq String Option Result Map Set Hashtbl Printf Stdlib Some None Ok Error true false print_endline print_string string_of_int int_of_string failwith raise begin end function module open",
    "nim": "int int64 uint float float64 bool string char seq array tuple ref ptr varargs Table HashSet Option true false nil echo result distinct converter method iterator include from import as const",
    "clj": "defn- defonce defrecord deftype println prn str inc dec assoc assoc-in update update-in get get-in conj cons first last rest next map mapv filter reduce apply count range vector hash-map keys vals empty? nil? some? string? not= when when-not if-let cond case doseq true false nil",
    "sql": "DISTINCT UNION ALL CROSS OUTER FULL ON WITH RECURSIVE CASE WHEN THEN ELSE END LIMIT OFFSET EXISTS IN LIKE ASC DESC IS NOT BETWEEN OVER PARTITION PRIMARY KEY FOREIGN REFERENCES VALUES SET INDEX VIEW DEFAULT INTEGER VARCHAR BOOLEAN TIMESTAMP",
}

# Members that are called and attributes that are read use different insertion rules.
METHODS = {
    "javascript": {
        "console": "log info warn error debug table time timeEnd group groupEnd clear trace assert",
        "document": "getElementById getElementsByClassName getElementsByTagName querySelector querySelectorAll createElement createTextNode addEventListener removeEventListener",
        "window": "addEventListener removeEventListener alert open close fetch setTimeout setInterval requestAnimationFrame",
        "JSON": "parse stringify", "Math": "abs min max ceil floor round random pow sqrt trunc",
        "Object": "keys entries values assign create freeze fromEntries hasOwn", "Promise": "resolve reject all allSettled race any then catch finally",
        "Array": "isArray from of map filter reduce find findIndex forEach includes indexOf join splice slice push pop sort reverse flat flatMap some every concat shift unshift",
        "String": "trim toLowerCase toUpperCase indexOf includes replace replaceAll split slice substring startsWith endsWith match padStart padEnd",
        "React": "useState useEffect useMemo useRef useContext useCallback useReducer createElement",
        "localStorage": "getItem setItem removeItem clear key", "Map": "get set has delete clear keys values entries",
    },
    "java": {"System": "currentTimeMillis nanoTime getenv getProperty exit", "out": "println print printf flush", "err": "println print printf",
             "String": "length isEmpty charAt substring contains equals equalsIgnoreCase startsWith endsWith split replace trim toLowerCase toUpperCase valueOf format",
             "Math": "abs min max round sqrt pow random", "Arrays": "sort asList copyOf stream toString", "List": "get add set remove size contains stream isEmpty clear", "Map": "get put remove keySet values containsKey size"},
    "csharp": {"Console": "WriteLine Write ReadLine ReadKey Read Clear SetCursorPosition", "Math": "Abs Max Min Round Sqrt Pow Floor Ceiling",
               "String": "Contains StartsWith EndsWith Split Trim Replace IndexOf ToLower ToUpper Substring Format Join IsNullOrEmpty IsNullOrWhiteSpace",
               "List": "Add AddRange Remove RemoveAt Clear Contains Find Select Where ToList Sort", "Task": "Run Delay WhenAll WhenAny FromResult",
               "File": "Exists ReadAllText ReadAllLines WriteAllText OpenRead", "Path": "Combine GetFileName GetExtension GetFullPath", "Guid": "NewGuid Parse TryParse"},
    "cpp": {"std": "sort find transform copy min max move swap make_pair make_unique make_shared getline to_string stoi accumulate reverse",
            "vector": "push_back emplace_back pop_back clear erase begin end size empty at front back reserve resize insert data", "string": "size length empty substr find append c_str begin end replace compare"},
    "go": {"fmt": "Print Println Printf Sprint Sprintf Sprintln Errorf Scan Scanln Fprintf Fprintln", "strings": "Contains HasPrefix HasSuffix Join Split TrimSpace ReplaceAll ToLower ToUpper",
           "os": "Open Create ReadFile WriteFile Getenv LookupEnv Exit Getwd", "json": "Marshal MarshalIndent Unmarshal NewEncoder NewDecoder", "time": "Now Since Sleep After Parse", "strconv": "Atoi Itoa ParseInt FormatInt", "http": "Get Post HandleFunc ListenAndServe NewRequest", "errors": "New Is As Unwrap"},
    "rs": {"Vec": "new with_capacity push pop iter into_iter len is_empty contains get insert remove clear extend collect", "String": "new from from_utf8 push_str push len as_str split trim chars contains replace to_string", "Option": "unwrap unwrap_or unwrap_or_default expect is_some is_none map and_then", "Result": "unwrap unwrap_or expect is_ok is_err map map_err", "io": "stdin stdout stderr"},
    "php": {"DateTime": "format modify getTimestamp setTimezone", "PDO": "prepare query exec beginTransaction commit rollBack"},
    "rb": {"File": "open read write exist? join dirname basename", "Array": "each map select reject reduce join push pop sort first last count empty?", "String": "strip split upcase downcase include? gsub length empty?"},
    "kt": {"String": "trim split substring lowercase uppercase startsWith endsWith contains replace", "List": "map filter forEach first last count joinToString isEmpty"},
    "swift": {"String": "lowercased uppercased contains hasPrefix hasSuffix split", "Array": "append removeLast map filter reduce sorted contains"},
    "scala": {"List": "map filter flatMap foreach foldLeft headOption mkString", "Future": "successful failed sequence map flatMap"},
    "dart": {"List": "add addAll remove clear map where forEach toList join", "String": "contains split trim replaceAll toUpperCase toLowerCase", "Future": "delayed wait value error"},
    "ex": {"IO": "puts inspect gets write", "Enum": "map filter reduce each count find join sort", "Map": "get put keys values merge fetch", "String": "split trim upcase downcase replace"},
    "erl": {"io": "format put_chars get_line read", "lists": "map filter foldl foldr reverse sort member append", "maps": "get put keys values find"},
    "jl": {"Base": "show getindex setindex! iterate size length convert promote_rule", "Statistics": "mean median std var"},
    "zig": {"debug": "print assert panic", "mem": "eql copyForwards splitScalar trim", "fs": "cwd openDirAbsolute", "fmt": "allocPrint bufPrint parseInt"},
    "sol": {"abi": "encode encodePacked decode encodeWithSelector encodeWithSignature encodeCall"},
    "lua": {"string": "sub find match gsub gmatch len format byte char lower upper rep reverse", "table": "insert remove sort concat pack unpack move", "math": "abs ceil floor max min random randomseed sqrt sin cos", "io": "open write read close lines", "os": "time date clock execute getenv"},
    "nim": {"seq": "add setLen delete insert pop find map filter join sort"},
    "r": {"stats": "lm glm predict median sd var cor t.test", "utils": "read.csv write.csv head tail"},
}

ATTRS = {
    "javascript": {"document": "body title head location cookie readyState", "window": "document location innerWidth innerHeight navigator localStorage", "Array": "length", "String": "length", "Math": "PI E", "Map": "size"},
    "java": {"System": "out err in", "Math": "PI E"},
    "csharp": {"System": "Console Math String DateTime Collections IO Text Linq Threading Net", "String": "Length Empty", "List": "Count Capacity", "DateTime": "Now UtcNow Today", "Environment": "NewLine MachineName UserName"},
    "cpp": {"std": "cout cerr cin endl string vector array map unordered_map set pair tuple size_t unique_ptr shared_ptr optional variant filesystem chrono"},
    "go": {"os": "Args Stdin Stdout Stderr", "time": "Second Minute Hour Millisecond Duration Time", "http": "Request ResponseWriter Client StatusOK MethodGet MethodPost"},
    "rs": {"std": "io fs env collections fmt path sync time thread process net", "collections": "HashMap HashSet BTreeMap BTreeSet"},
    "kt": {"String": "length", "List": "size"}, "swift": {"String": "count isEmpty", "Array": "count first last isEmpty"},
    "scala": {"List": "head tail size length isEmpty"}, "dart": {"List": "length first last isEmpty", "String": "length isEmpty"},
    "zig": {"std": "debug mem heap fmt io fs math testing ArrayList Allocator"},
    "sol": {"msg": "sender value data sig", "block": "timestamp number chainid gaslimit basefee", "tx": "origin gasprice"},
    "hs": {"List": "sort sortBy intercalate nub group find foldl' transpose", "Map": "fromList toList lookup insert empty keys elems"},
    "fs": {"List": "map filter fold iter choose collect length head tail rev sort", "Seq": "map filter fold iter toList toArray", "Array": "map filter fold iter create length", "Console": "WriteLine ReadLine"},
    "ml": {"List": "map iter filter fold_left fold_right length rev hd tl find", "Array": "make init map length get set", "Printf": "printf sprintf fprintf eprintf"},
    "clj": {"str": "join split trim replace upper-case lower-case includes? starts-with? ends-with? blank?"},
    "m": {"NSString": "stringWithFormat stringWithUTF8String alloc new", "NSArray": "array arrayWithObjects alloc new"},
}


@lru_cache(maxsize=None)
def globals_for(language):
    result = {}
    for key in dict.fromkeys((FAMILY.get(language), "ts" if language == "tsx" else None,
                              "jsx" if language == "tsx" else None, "m" if language == "mm" else None, language)):
        if not key:
            continue
        for group, kind in ((SYMBOLS, "builtin"), (FUNCTIONS, "function")):
            for name in group.get(key, "").split():
                result[name] = CompletionItem(name, kind)
    return tuple(result.values())


def members_for(language, receiver):
    family = FAMILY.get(language, language)
    for group, kind in ((METHODS, "method"), (ATTRS, "member")):
        for name in group.get(language, {}).get(receiver, group.get(family, {}).get(receiver, "")).split():
            yield CompletionItem(name, kind)
