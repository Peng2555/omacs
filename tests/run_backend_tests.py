#!/usr/bin/env python3
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "server"))

import bioinfo_server as backend  # noqa: E402


def main() -> None:
    tmp_root = ROOT / "server" / "data" / "test_runs"
    tmp = tmp_root / f"run_{backend.uuid.uuid4().hex}"
    tmp.mkdir(parents=True, exist_ok=True)
    try:
        backend.DATA_DIR = tmp
        backend.DB_PATH = tmp / "test.sqlite3"
        backend.PBKDF2_ROUNDS = 1000
        backend.init_db()
        with backend.db_connect() as conn:
            admin = conn.execute("SELECT * FROM users WHERE username = 'admin'").fetchone()
            assert admin is not None
            project_id = backend.new_id("project")
            conn.execute(
                """
                INSERT INTO projects (id, name, organism, description, created_by, created_at, updated_at)
                VALUES (?, 'Backend Test', 'Oryza sativa', 'test', ?, ?, ?)
                """,
                (project_id, admin["id"], backend.utc_now(), backend.utc_now()),
            )
            conn.execute(
                "INSERT INTO project_members (project_id, user_id, role) VALUES (?, ?, 'owner')",
                (project_id, admin["id"]),
            )
            wechat_user = backend.find_or_create_wechat_user(conn, openid="local_test_openid", nickname="扫码用户")
            assert wechat_user["role"] == "researcher"
            assert wechat_user["auth_provider"] == "wechat"
            wx_project_id = backend.new_id("project")
            conn.execute(
                """
                INSERT INTO projects (id, name, organism, description, created_by, created_at, updated_at)
                VALUES (?, 'WeChat Private Project', 'Private species', 'isolated', ?, ?, ?)
                """,
                (wx_project_id, wechat_user["id"], backend.utc_now(), backend.utc_now()),
            )
            conn.execute(
                "INSERT INTO project_members (project_id, user_id, role) VALUES (?, ?, 'owner')",
                (wx_project_id, wechat_user["id"]),
            )
            visible_to_wechat = conn.execute(
                """
                SELECT projects.id FROM projects
                JOIN project_members ON project_members.project_id = projects.id
                WHERE project_members.user_id = ?
                ORDER BY projects.created_at DESC
                """,
                (wechat_user["id"],),
            ).fetchall()
            assert [row["id"] for row in visible_to_wechat] == [wx_project_id]

            metadata_columns, metadata_rows, _ = backend.parse_table(
                """sample\tgroup
CK_1\tControl
CK_2\tControl
DR_1\tDrought
DR_2\tDrought
"""
            )
            expression_columns, expression_rows, _ = backend.parse_table(
                """gene_id\tsymbol\tCK_1\tCK_2\tDR_1\tDR_2
GeneA\tA\t10\t11\t30\t32
GeneB\tB\t40\t42\t15\t16
GeneC\tC\t8\t9\t8\t9
"""
            )
            annotation_columns, annotation_rows, _ = backend.parse_table(
                """gene_id\tdescription\tGO\tKEGG
GeneA\tDrought response regulator\tGO:0009414\tosa04075
GeneB\tPrimary metabolism enzyme\tGO:0008152\tosa01100
"""
            )
            sequence_columns, sequence_rows, _ = backend.parse_fasta(
                """>GeneSeqA drought-response candidate
ATGGCTGGTGGTGGTGGTGGTAAGACTTAA
>GeneSeqB short transcript
ATGAAATTTGGGCCCTAA
"""
            )
            motif_columns, motif_rows, _ = backend.parse_table(
                """motif_id\tpattern\ttarget_type\tdescription\tGO\tpathway
custom_mag\tMAG\tprotein\tcustom translated ORF motif\tGO:9999999\tcustom motif scan
"""
            )
            metadata_id = backend.create_dataset(
                conn,
                project_id=project_id,
                name="metadata",
                omics_type="custom",
                data_type="metadata",
                source_file="metadata.tsv",
                columns=metadata_columns,
                rows=metadata_rows,
                created_by=admin["id"],
            )
            expression_id = backend.create_dataset(
                conn,
                project_id=project_id,
                name="expression",
                omics_type="transcriptome",
                data_type="expression",
                source_file="expression.tsv",
                columns=expression_columns,
                rows=expression_rows,
                created_by=admin["id"],
            )
            annotation_id = backend.create_dataset(
                conn,
                project_id=project_id,
                name="gene_annotation",
                omics_type="transcriptome",
                data_type="annotation",
                source_file="gene_annotation.tsv",
                columns=annotation_columns,
                rows=annotation_rows,
                created_by=admin["id"],
            )
            sequence_id = backend.create_dataset(
                conn,
                project_id=project_id,
                name="candidate_sequences",
                omics_type="transcriptome",
                data_type="sequence",
                source_file="candidate_sequences.fasta",
                columns=sequence_columns,
                rows=sequence_rows,
                created_by=admin["id"],
            )
            motif_id = backend.create_dataset(
                conn,
                project_id=project_id,
                name="custom_motifs",
                omics_type="custom",
                data_type="annotation",
                source_file="custom_motifs.tsv",
                columns=motif_columns,
                rows=motif_rows,
                created_by=admin["id"],
            )

            qc_summary, qc_dataset_id = backend.workflow_matrix_qc(
                conn, project_id, admin["id"], {"dataset_id": expression_id}
            )
            assert qc_summary["numeric_columns"] == 4
            assert qc_dataset_id

            diff_summary, diff_dataset_id = backend.workflow_group_differential(
                conn,
                project_id,
                admin["id"],
                {
                    "dataset_id": expression_id,
                    "metadata_dataset_id": metadata_id,
                    "sample_column": "sample",
                    "group_column": "group",
                    "control_group": "Control",
                    "case_group": "Drought",
                    "pseudocount": 1,
                },
            )
            assert diff_summary["features_tested"] == 3
            diff_row = conn.execute("SELECT * FROM datasets WHERE id = ?", (diff_dataset_id,)).fetchone()
            diff_rows = json.loads(diff_row["rows_json"])
            assert diff_rows[0]["padj"] != ""
            assert any(row["feature_id"] == "GeneA" and row["regulation"] == "up" for row in diff_rows)

            sig_summary, sig_dataset_id = backend.workflow_significant_filter(
                conn,
                project_id,
                admin["id"],
                {"dataset_id": diff_dataset_id, "fc_threshold": 1, "p_threshold": 1},
            )
            assert sig_summary["significant_count"] >= 2
            assert sig_dataset_id

            ann_summary, ann_dataset_id = backend.workflow_gene_annotation(
                conn,
                project_id,
                admin["id"],
                {
                    "dataset_id": diff_dataset_id,
                    "annotation_dataset_id": annotation_id,
                    "input_id_column": "feature_id",
                    "annotation_id_column": "gene_id",
                    "annotation_columns": ["description", "GO", "KEGG"],
                },
            )
            assert ann_summary["annotated_rows"] == 2
            ann_row = conn.execute("SELECT * FROM datasets WHERE id = ?", (ann_dataset_id,)).fetchone()
            ann_rows = json.loads(ann_row["rows_json"])
            gene_a = next(row for row in ann_rows if row["feature_id"] == "GeneA")
            gene_c = next(row for row in ann_rows if row["feature_id"] == "GeneC")
            assert gene_a["ann_description"] == "Drought response regulator"
            assert gene_a["ann_GO"] == "GO:0009414"
            assert gene_c["annotation_status"] == "unmatched"

            seq_summary, seq_dataset_id = backend.workflow_sequence_function_annotation(
                conn,
                project_id,
                admin["id"],
                {
                    "dataset_id": sequence_id,
                    "id_column": "sequence_id",
                    "sequence_column": "sequence",
                    "motif_dataset_id": motif_id,
                },
            )
            assert seq_summary["sequences_annotated"] == 2
            seq_row = conn.execute("SELECT * FROM datasets WHERE id = ?", (seq_dataset_id,)).fetchone()
            seq_rows = json.loads(seq_row["rows_json"])
            seq_a = next(row for row in seq_rows if row["sequence_id"] == "GeneSeqA")
            assert seq_a["sequence_type"] == "nucleotide"
            assert seq_a["longest_orf_aa_length"] >= 8
            assert "walker_a_p_loop" in seq_a["motif_hits"]
            assert "custom_mag" in seq_a["motif_hits"]

            mock_db = tmp / "mock.dmnd"
            mock_db.write_text("mock database marker", encoding="utf-8")
            homology_summary, homology_dataset_id = backend.workflow_homology_search_annotation(
                conn,
                project_id,
                admin["id"],
                {
                    "dataset_id": sequence_id,
                    "id_column": "sequence_id",
                    "sequence_column": "sequence",
                    "search_engine": "diamond",
                    "program": "blastx",
                    "database_path": str(mock_db),
                    "evalue": "1e-5",
                    "max_target_seqs": 5,
                    "threads": 1,
                    "mock_outfmt6": "GeneSeqA\tsp|P00001|DREB2A\t92.5\t120\t2\t0\t1\t120\t4\t123\t1e-50\t220\tDehydration-responsive element-binding protein 2A\n",
                },
            )
            assert homology_summary["hits"] == 1
            homology_row = conn.execute("SELECT * FROM datasets WHERE id = ?", (homology_dataset_id,)).fetchone()
            homology_rows = json.loads(homology_row["rows_json"])
            assert homology_rows[0]["qseqid"] == "GeneSeqA"
            assert homology_rows[0]["search_engine"] == "diamond"
            assert "Dehydration-responsive" in homology_rows[0]["subject_annotation"]

        print("backend workflow tests passed")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
