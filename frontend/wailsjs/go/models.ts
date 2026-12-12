export namespace binding {
	
	export class AppInfo {
	    version: string;
	    data_dir: string;
	    os: string;
	    implementation: string;
	    sidecar: sidecar.Status;
	
	    static createFrom(source: any = {}) {
	        return new AppInfo(source);
	    }
	
	    constructor(source: any = {}) {
	        if ('string' === typeof source) source = JSON.parse(source);
	        this.version = source["version"];
	        this.data_dir = source["data_dir"];
	        this.os = source["os"];
	        this.implementation = source["implementation"];
	        this.sidecar = this.convertValues(source["sidecar"], sidecar.Status);
	    }
	
		convertValues(a: any, classs: any, asMap: boolean = false): any {
		    if (!a) {
		        return a;
		    }
		    if (a.slice && a.map) {
		        return (a as any[]).map(elem => this.convertValues(elem, classs));
		    } else if ("object" === typeof a) {
		        if (asMap) {
		            for (const key of Object.keys(a)) {
		                a[key] = new classs(a[key]);
		            }
		            return a;
		        }
		        return new classs(a);
		    }
		    return a;
		}
	}
	export class Diagnostics {
	    sidecar_status: sidecar.Status;
	    stderr_tail: string;
	    data_dir: string;
	    log_dir: string;
	
	    static createFrom(source: any = {}) {
	        return new Diagnostics(source);
	    }
	
	    constructor(source: any = {}) {
	        if ('string' === typeof source) source = JSON.parse(source);
	        this.sidecar_status = this.convertValues(source["sidecar_status"], sidecar.Status);
	        this.stderr_tail = source["stderr_tail"];
	        this.data_dir = source["data_dir"];
	        this.log_dir = source["log_dir"];
	    }
	
		convertValues(a: any, classs: any, asMap: boolean = false): any {
		    if (!a) {
		        return a;
		    }
		    if (a.slice && a.map) {
		        return (a as any[]).map(elem => this.convertValues(elem, classs));
		    } else if ("object" === typeof a) {
		        if (asMap) {
		            for (const key of Object.keys(a)) {
		                a[key] = new classs(a[key]);
		            }
		            return a;
		        }
		        return new classs(a);
		    }
		    return a;
		}
	}
	export class PreviewData {
	    kind: string;
	    mime: string;
	    text?: string;
	    data_url?: string;
	    size: number;
	    truncated: boolean;
	    message?: string;
	
	    static createFrom(source: any = {}) {
	        return new PreviewData(source);
	    }
	
	    constructor(source: any = {}) {
	        if ('string' === typeof source) source = JSON.parse(source);
	        this.kind = source["kind"];
	        this.mime = source["mime"];
	        this.text = source["text"];
	        this.data_url = source["data_url"];
	        this.size = source["size"];
	        this.truncated = source["truncated"];
	        this.message = source["message"];
	    }
	}
	export class Settings {
	    llm: config.LLM;
	    rag: config.RAG;
	    audio: config.Audio;
	    ui: config.UI;
	    privacy: config.Privacy;
	    has_api_key: boolean;
	
	    static createFrom(source: any = {}) {
	        return new Settings(source);
	    }
	
	    constructor(source: any = {}) {
	        if ('string' === typeof source) source = JSON.parse(source);
	        this.llm = this.convertValues(source["llm"], config.LLM);
	        this.rag = this.convertValues(source["rag"], config.RAG);
	        this.audio = this.convertValues(source["audio"], config.Audio);
	        this.ui = this.convertValues(source["ui"], config.UI);
	        this.privacy = this.convertValues(source["privacy"], config.Privacy);
	        this.has_api_key = source["has_api_key"];
	    }
	
		convertValues(a: any, classs: any, asMap: boolean = false): any {
		    if (!a) {
		        return a;
		    }
		    if (a.slice && a.map) {
		        return (a as any[]).map(elem => this.convertValues(elem, classs));
		    } else if ("object" === typeof a) {
		        if (asMap) {
		            for (const key of Object.keys(a)) {
		                a[key] = new classs(a[key]);
		            }
		            return a;
		        }
		        return new classs(a);
		    }
		    return a;
		}
	}
	export class TestResult {
	    ok: boolean;
	    latency_ms: number;
	    message?: string;
	
	    static createFrom(source: any = {}) {
	        return new TestResult(source);
	    }
	
	    constructor(source: any = {}) {
	        if ('string' === typeof source) source = JSON.parse(source);
	        this.ok = source["ok"];
	        this.latency_ms = source["latency_ms"];
	        this.message = source["message"];
	    }
	}

}

export namespace config {
	
	export class Audio {
	    model: string;
	
	    static createFrom(source: any = {}) {
	        return new Audio(source);
	    }
	
	    constructor(source: any = {}) {
	        if ('string' === typeof source) source = JSON.parse(source);
	        this.model = source["model"];
	    }
	}
	export class LLM {
	    provider: string;
	    base_url: string;
	    model: string;
	    temperature: number;
	    max_tokens: number;
	    timeout_seconds: number;
	
	    static createFrom(source: any = {}) {
	        return new LLM(source);
	    }
	
	    constructor(source: any = {}) {
	        if ('string' === typeof source) source = JSON.parse(source);
	        this.provider = source["provider"];
	        this.base_url = source["base_url"];
	        this.model = source["model"];
	        this.temperature = source["temperature"];
	        this.max_tokens = source["max_tokens"];
	        this.timeout_seconds = source["timeout_seconds"];
	    }
	}
	export class Privacy {
	    log_content: boolean;
	
	    static createFrom(source: any = {}) {
	        return new Privacy(source);
	    }
	
	    constructor(source: any = {}) {
	        if ('string' === typeof source) source = JSON.parse(source);
	        this.log_content = source["log_content"];
	    }
	}
	export class RAG {
	    top_k: number;
	    min_score: number;
	    chunk_size: number;
	    chunk_overlap: number;
	    max_context_tokens: number;
	    enable_rerank: boolean;
	
	    static createFrom(source: any = {}) {
	        return new RAG(source);
	    }
	
	    constructor(source: any = {}) {
	        if ('string' === typeof source) source = JSON.parse(source);
	        this.top_k = source["top_k"];
	        this.min_score = source["min_score"];
	        this.chunk_size = source["chunk_size"];
	        this.chunk_overlap = source["chunk_overlap"];
	        this.max_context_tokens = source["max_context_tokens"];
	        this.enable_rerank = source["enable_rerank"];
	    }
	}
	export class UI {
	    theme: string;
	    locale: string;
	
	    static createFrom(source: any = {}) {
	        return new UI(source);
	    }
	
	    constructor(source: any = {}) {
	        if ('string' === typeof source) source = JSON.parse(source);
	        this.theme = source["theme"];
	        this.locale = source["locale"];
	    }
	}

}

export namespace model {
	
	export class AudioModelStatus {
	    name: string;
	    state: string;
	    done: number;
	    total: number;
	    error: string;
	
	    static createFrom(source: any = {}) {
	        return new AudioModelStatus(source);
	    }
	
	    constructor(source: any = {}) {
	        if ('string' === typeof source) source = JSON.parse(source);
	        this.name = source["name"];
	        this.state = source["state"];
	        this.done = source["done"];
	        this.total = source["total"];
	        this.error = source["error"];
	    }
	}
	export class Citation {
	    index: number;
	    chunk_id: string;
	    root_id: string;
	    rel_path: string;
	    abs_path: string;
	    display_name: string;
	    locator: string;
	    title_path: string;
	    snippet: string;
	    score: number;
	
	    static createFrom(source: any = {}) {
	        return new Citation(source);
	    }
	
	    constructor(source: any = {}) {
	        if ('string' === typeof source) source = JSON.parse(source);
	        this.index = source["index"];
	        this.chunk_id = source["chunk_id"];
	        this.root_id = source["root_id"];
	        this.rel_path = source["rel_path"];
	        this.abs_path = source["abs_path"];
	        this.display_name = source["display_name"];
	        this.locator = source["locator"];
	        this.title_path = source["title_path"];
	        this.snippet = source["snippet"];
	        this.score = source["score"];
	    }
	}
	export class Message {
	    id: string;
	    session_id: string;
	    role: string;
	    content: string;
	    citations: Citation[];
	    no_hit: boolean;
	    finish_reason: string;
	    trace_id?: string;
	    created_at: string;
	
	    static createFrom(source: any = {}) {
	        return new Message(source);
	    }
	
	    constructor(source: any = {}) {
	        if ('string' === typeof source) source = JSON.parse(source);
	        this.id = source["id"];
	        this.session_id = source["session_id"];
	        this.role = source["role"];
	        this.content = source["content"];
	        this.citations = this.convertValues(source["citations"], Citation);
	        this.no_hit = source["no_hit"];
	        this.finish_reason = source["finish_reason"];
	        this.trace_id = source["trace_id"];
	        this.created_at = source["created_at"];
	    }
	
		convertValues(a: any, classs: any, asMap: boolean = false): any {
		    if (!a) {
		        return a;
		    }
		    if (a.slice && a.map) {
		        return (a as any[]).map(elem => this.convertValues(elem, classs));
		    } else if ("object" === typeof a) {
		        if (asMap) {
		            for (const key of Object.keys(a)) {
		                a[key] = new classs(a[key]);
		            }
		            return a;
		        }
		        return new classs(a);
		    }
		    return a;
		}
	}
	export class Root {
	    id: string;
	    path: string;
	    display_name: string;
	    is_dir: boolean;
	    file_count: number;
	    indexed_at?: string;
	    created_at: string;
	
	    static createFrom(source: any = {}) {
	        return new Root(source);
	    }
	
	    constructor(source: any = {}) {
	        if ('string' === typeof source) source = JSON.parse(source);
	        this.id = source["id"];
	        this.path = source["path"];
	        this.display_name = source["display_name"];
	        this.is_dir = source["is_dir"];
	        this.file_count = source["file_count"];
	        this.indexed_at = source["indexed_at"];
	        this.created_at = source["created_at"];
	    }
	}
	export class Session {
	    id: string;
	    title: string;
	    created_at: string;
	    updated_at: string;
	    message_count: number;
	
	    static createFrom(source: any = {}) {
	        return new Session(source);
	    }
	
	    constructor(source: any = {}) {
	        if ('string' === typeof source) source = JSON.parse(source);
	        this.id = source["id"];
	        this.title = source["title"];
	        this.created_at = source["created_at"];
	        this.updated_at = source["updated_at"];
	        this.message_count = source["message_count"];
	    }
	}

}

export namespace sidecar {
	
	export class Status {
	    state: string;
	    port: number;
	    version: string;
	    code?: string;
	    message?: string;
	
	    static createFrom(source: any = {}) {
	        return new Status(source);
	    }
	
	    constructor(source: any = {}) {
	        if ('string' === typeof source) source = JSON.parse(source);
	        this.state = source["state"];
	        this.port = source["port"];
	        this.version = source["version"];
	        this.code = source["code"];
	        this.message = source["message"];
	    }
	}

}

