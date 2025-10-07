# -*- coding: utf-8 -*-

from odoo import models, fields, api

class ProductProduct(models.Model):
    _inherit = 'product.product'
    old_id = fields.Integer(string="Antiguo id", copy=False, readonly=True)

    def colocarme_antiguo_id(self):
        actualizando = 0
        all_products = self.env['product.product'].search([])
        print("all_products ", all_products)
        for product in all_products:
            product.old_id = product.product_tmpl_id.old_id
            actualizando += 1
            print("product.old_id ", product.old_id)
            print("")
        print("Total actualizados ", actualizando, " de ", len(all_products))
