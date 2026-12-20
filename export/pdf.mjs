
import fs from "node:fs/promises";
import path from "node:path";
import { spawn } from "node:child_process";

console.log(process.argv)
const inputFile = process.argv[2] ?? "combined.md";
const outputFile = process.argv[3] ?? "combined.pdf";
const templateFile = process.argv[4] ?? "./templates/tractor.tex";

async function exists(file) {
    try {
        await fs.access(file);
        return true;
    } catch {
        return false;
    }
}

async function run(command, args) {
    return new Promise((resolve, reject) => {
        const child = spawn(command, args, {
            stdio: "inherit",
            shell: process.platform === "win32",
        });

        child.on("error", reject);

        child.on("close", (code) => {
            if (code === 0) {
                resolve();
            } else {
                reject(new Error(`${command} exited with code ${code}`));
            }
        });
    });
}

if (!await exists(inputFile)) {
    throw new Error(`Input Markdown file not found: ${inputFile}`);
}

if (!await exists(templateFile)) {
    console.log(templateFile)
    throw new Error(`LaTeX template not found: ${templateFile}`);
}

await run("pandoc", [
    inputFile,
    "--from=gfm",
    "--to=latex",
    `--template=${templateFile}`,
    `--output=${outputFile}`,
    "--pdf-engine=xelatex",
    "--standalone",
    "--number-sections"
]);

console.log(`PDF generated: ${outputFile}`);
